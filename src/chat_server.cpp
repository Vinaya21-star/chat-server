#include "chat_server.h"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sys/signalfd.h>
#include <sys/socket.h>

#include <algorithm>
#include <cerrno>
#include <csignal>
#include <iostream>
#include <stdexcept>
#include <system_error>
#include <utility>
#include <vector>

#include "extract_lines.h"
#include "protocol.h"
#include "send_pending.h"

namespace {

// How much we hold for a client that reads too slowly. The kernel's socket
// buffers come on top of this.
constexpr std::size_t kMaxUnsent = 64 * 1024;

constexpr int kAcceptRetryMs = 1000;

[[noreturn]] void throw_errno(const std::string& what) {
  throw std::system_error(errno, std::generic_category(), what);
}

void set_option(int fd, int level, int option, int value) {
  if (setsockopt(fd, level, option, &value, sizeof value) < 0) {
    throw_errno("setsockopt");
  }
}

// Not a failure: the socket has nothing for us now, or a signal interrupted us.
bool is_try_again(int error) {
  return error == EAGAIN || error == EWOULDBLOCK || error == EINTR;
}

}  // namespace

ChatServer::ChatServer(int port, const std::string& host) {
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_port = htons(static_cast<uint16_t>(port));
  if (inet_pton(AF_INET, host.c_str(), &address.sin_addr) != 1) {
    throw std::invalid_argument("not an IPv4 address: " + host);
  }

  listen_fd_ =
      UniqueFd(socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0));
  if (listen_fd_.get() < 0) throw_errno("socket");

  // Connections from the previous run stay in TIME_WAIT for a minute. Without
  // this, a restart in that time fails with "address already in use".
  set_option(listen_fd_.get(), SOL_SOCKET, SO_REUSEADDR, 1);

  // A client that loses power or network never says goodbye. Let the kernel ask
  // after 60 quiet seconds, and drop the connection after 3 questions, 10
  // seconds apart, without an answer. Accepted sockets inherit these options.
  set_option(listen_fd_.get(), SOL_SOCKET, SO_KEEPALIVE, 1);
  set_option(listen_fd_.get(), IPPROTO_TCP, TCP_KEEPIDLE, 60);
  set_option(listen_fd_.get(), IPPROTO_TCP, TCP_KEEPINTVL, 10);
  set_option(listen_fd_.get(), IPPROTO_TCP, TCP_KEEPCNT, 3);

  if (bind(listen_fd_.get(), reinterpret_cast<const sockaddr*>(&address),
           sizeof address) < 0) {
    throw_errno("bind");
  }
  if (listen(listen_fd_.get(), SOMAXCONN) < 0) throw_errno("listen");

  // Take Ctrl-C and kill as input to the poll loop. A normal signal handler
  // could run just before poll goes to sleep, and we would miss it.
  sigset_t stop_signals;
  sigemptyset(&stop_signals);
  sigaddset(&stop_signals, SIGINT);
  sigaddset(&stop_signals, SIGTERM);
  if (sigprocmask(SIG_BLOCK, &stop_signals, nullptr) < 0) {
    throw_errno("sigprocmask");
  }
  signal_fd_ = UniqueFd(signalfd(-1, &stop_signals, SFD_CLOEXEC));
  if (signal_fd_.get() < 0) throw_errno("signalfd");
}

int ChatServer::port() const {
  sockaddr_in address{};
  socklen_t size = sizeof address;
  if (getsockname(listen_fd_.get(), reinterpret_cast<sockaddr*>(&address),
                  &size) < 0) {
    throw_errno("getsockname");
  }
  return ntohs(address.sin_port);
}

void ChatServer::run() {
  while (true) {
    std::vector<pollfd> ready;
    // poll skips negative descriptors.
    ready.push_back({accept_paused_ ? -1 : listen_fd_.get(), POLLIN, 0});
    ready.push_back({signal_fd_.get(), POLLIN, 0});
    for (const auto& [fd, client] : clients_) {
      // A socket is nearly always writable, so asking for POLLOUT with nothing
      // to send would wake us at once, every time, and use a full CPU core.
      const short events = client.out.empty() ? POLLIN : POLLIN | POLLOUT;
      ready.push_back({fd, events, 0});
    }

    // -1: sleep until something happens, so an idle server uses no CPU.
    const int timeout_ms = accept_paused_ ? kAcceptRetryMs : -1;
    if (poll(ready.data(), ready.size(), timeout_ms) < 0) {
      if (errno == EINTR) continue;
      throw_errno("poll");
    }

    if (ready[1].revents != 0) return;
    if (ready[0].revents != 0 || accept_paused_) accept_clients();
    for (std::size_t i = 2; i < ready.size(); ++i) {
      Client& client = clients_.at(ready[i].fd);
      if (client.closing) continue;  // dropped by a broadcast in this pass
      if (ready[i].revents & POLLOUT) write_to(client);
      // poll reports POLLHUP and POLLERR without being asked. Reading handles
      // those too: recv returns 0 or the error, and the client gets removed.
      if (ready[i].revents & ~POLLOUT) read_from(client);
    }
    remove_closed_clients();
  }
}

void ChatServer::accept_clients() {
  const bool was_paused = std::exchange(accept_paused_, false);
  while (true) {
    const int fd = accept4(listen_fd_.get(), nullptr, nullptr,
                           SOCK_NONBLOCK | SOCK_CLOEXEC);
    if (fd >= 0) {
      clients_[fd].fd = UniqueFd(fd);
      continue;
    }
    if (errno == EAGAIN || errno == EWOULDBLOCK) return;  // nobody is waiting
    if (errno == EINTR || errno == ECONNABORTED) continue;

    // Most likely EMFILE: we are out of descriptors. The connection stays in
    // the kernel's queue, so poll would report it again at once and we would
    // spin. Look away from the listening socket for a moment instead.
    accept_paused_ = true;
    if (!was_paused) {
      std::cerr << "can't accept clients for now: "
                << std::generic_category().message(errno) << std::endl;
    }
    return;
  }
}

void ChatServer::read_from(Client& client) {
  // One recv per pass keeps it fair: a client that sends without pause can't
  // hold up the others. poll reports it again if there is more to read.
  char chunk[4096];
  const ssize_t received = recv(client.fd.get(), chunk, sizeof chunk, 0);
  if (received < 0) {
    if (!is_try_again(errno)) client.closing = true;
    return;
  }
  if (received == 0) {
    client.closing = true;
    return;
  }

  client.in.append(chunk, static_cast<std::size_t>(received));
  for (const std::string& line : extract_lines(client.in)) {
    if (line.size() > kMaxLine) {
      reject_long_line(client);
    } else {
      handle_line(client, line);
    }
    if (client.closing) return;
  }
  // Also checked before the newline arrives. Otherwise a client that never
  // sends one could fill our memory.
  if (is_partial_line_too_long(client.in)) reject_long_line(client);
}

void ChatServer::reject_long_line(Client& client) {
  queue_text(client, "ERR line too long\n");
  client.closing = true;
}

void ChatServer::write_to(Client& client) {
  if (!send_pending(client.fd.get(), client.out)) client.closing = true;
}

void ChatServer::handle_line(Client& client, const std::string& line) {
  if (line.starts_with("NICK ")) {
    set_name(client, line.substr(5));
  } else if (line.starts_with("MSG ")) {
    say(client, line.substr(4));
  } else if (line == "LIST") {
    list_names(client);
  } else if (line == "QUIT") {
    client.closing = true;
  } else {
    queue_text(client, "ERR unknown command\n");
  }
}

void ChatServer::set_name(Client& client, const std::string& name) {
  if (!is_valid_name(name)) {
    queue_text(client,
               "ERR name must be 1-20 letters, digits or underscores\n");
    return;
  }
  for (const auto& [fd, other] : clients_) {
    if (&other != &client && other.name == name) {
      queue_text(client, "ERR name taken\n");
      return;
    }
  }
  if (client.name == name) return;

  const std::string old_name = std::exchange(client.name, name);
  if (old_name.empty()) {
    broadcast(client, "* " + name + " joined\n");
  } else {
    broadcast(client, "* " + old_name + " is now " + name + "\n");
  }
}

void ChatServer::list_names(Client& client) {
  // Lines from the server itself start with "*", which no name can contain, so
  // nobody can fake one with MSG.
  std::string reply = "* users:";
  for (const auto& [fd, other] : clients_) {
    if (!other.name.empty()) reply += " " + other.name;
  }
  queue_text(client, reply + "\n");
}

void ChatServer::say(Client& client, const std::string& message) {
  if (client.name.empty()) {
    queue_text(client, "ERR pick a name first\n");
    return;
  }
  broadcast(client, client.name + ": " + message + "\n");
}

// Sends to everyone in the room but `from`. A client is in the room once it has
// a name. This loops over clients_, so nothing called from here may add or
// remove clients.
void ChatServer::broadcast(const Client& from, const std::string& line) {
  for (auto& [fd, client] : clients_) {
    if (&client != &from && !client.name.empty() && !client.closing) {
      queue_text(client, line);
    }
  }
}

void ChatServer::queue_text(Client& client, std::string_view text) {
  if (client.out.size() + text.size() > kMaxUnsent) {
    // When many clients talk in the same pass, even a fast reader can have this
    // much queued, because we haven't tried to send any of it yet. So try now,
    // and only blame the client if its socket is full. (Linux reports POLLOUT
    // only once about a third of the socket's buffer is free, so this can work
    // even when poll said nothing.)
    write_to(client);
    if (client.out.size() + text.size() > kMaxUnsent) {
      client.out.clear();
      client.closing = true;  // removed after the pass: we may be in broadcast
      return;
    }
  }
  client.out += text;
}

void ChatServer::remove_closed_clients() {
  // Start over after each removal: announcing that one client left can find
  // out that another connection is broken too. Each round removes a client, so
  // this ends.
  while (true) {
    const auto it = std::ranges::find_if(
        clients_, [](const auto& entry) { return entry.second.closing; });
    if (it == clients_.end()) return;

    Client gone = std::move(it->second);
    clients_.erase(it);
    // One last try, so that LIST followed by QUIT still gets its reply. What
    // the socket doesn't take now is dropped: waiting for it would let a client
    // that never reads stay forever.
    if (!gone.out.empty()) write_to(gone);
    if (!gone.name.empty()) broadcast(gone, "* " + gone.name + " left\n");
  }  // `gone` closes the socket here
}
