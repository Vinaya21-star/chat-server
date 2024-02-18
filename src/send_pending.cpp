#include "send_pending.h"

#include <sys/socket.h>

#include <cerrno>

bool send_pending(int fd, std::string& out) {
  // MSG_NOSIGNAL: writing to a closed connection must return an error, not
  // kill the server with SIGPIPE.
  const ssize_t sent = send(fd, out.data(), out.size(), MSG_NOSIGNAL);
  if (sent < 0) {
    // Not failures: the socket is full, or a signal interrupted us.
    return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR;
  }
  // send may take only a part. The rest stays for the next call.
  out.erase(0, static_cast<std::size_t>(sent));
  return true;
}
