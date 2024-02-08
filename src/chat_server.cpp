#include "chat_server.h"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>

#include <cerrno>
#include <stdexcept>
#include <system_error>

namespace {

[[noreturn]] void throw_errno(const std::string& what) {
  throw std::system_error(errno, std::generic_category(), what);
}

}  // namespace

ChatServer::ChatServer(int port, const std::string& host) {
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_port = htons(static_cast<uint16_t>(port));
  if (inet_pton(AF_INET, host.c_str(), &address.sin_addr) != 1) {
    throw std::invalid_argument("not an IPv4 address: " + host);
  }

  listen_fd_ = UniqueFd(socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0));
  if (listen_fd_.get() < 0) throw_errno("socket");

  // Connections from the previous run stay in TIME_WAIT for a minute. Without
  // this, a restart in that time fails with "address already in use".
  const int on = 1;
  if (setsockopt(listen_fd_.get(), SOL_SOCKET, SO_REUSEADDR, &on, sizeof on) <
      0) {
    throw_errno("setsockopt SO_REUSEADDR");
  }
  if (bind(listen_fd_.get(), reinterpret_cast<const sockaddr*>(&address),
           sizeof address) < 0) {
    throw_errno("bind");
  }
  if (listen(listen_fd_.get(), SOMAXCONN) < 0) throw_errno("listen");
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
    const UniqueFd client(accept(listen_fd_.get(), nullptr, nullptr));
    if (client.get() < 0) throw_errno("accept");

    char chunk[4096];
    ssize_t received;
    while ((received = recv(client.get(), chunk, sizeof chunk, 0)) > 0) {
      // MSG_NOSIGNAL: writing to a closed connection must return an error, not
      // kill the server with SIGPIPE.
      if (send(client.get(), chunk, static_cast<size_t>(received),
               MSG_NOSIGNAL) < 0) {
        break;
      }
    }
  }
}
