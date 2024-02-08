#pragma once

#include <string>

#include "unique_fd.h"

class ChatServer {
 public:
  // Starts listening. Port 0 lets the kernel pick a free port; port() tells
  // which one. Throws std::system_error if the address can't be used.
  explicit ChatServer(int port, const std::string& host = "127.0.0.1");

  int port() const;
  void run();

 private:
  UniqueFd listen_fd_;
};
