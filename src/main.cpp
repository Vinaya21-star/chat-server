#include <charconv>
#include <exception>
#include <iostream>
#include <string>

#include "chat_server.h"

namespace {

constexpr int kDefaultPort = 5555;

// Returns -1 unless the whole text is a number from 0 to 65535.
int parse_port(const std::string& text) {
  int port = -1;
  const char* end = text.data() + text.size();
  const auto [stop, error] = std::from_chars(text.data(), end, port);
  if (error != std::errc{} || stop != end || port < 0 || port > 65535) {
    return -1;
  }
  return port;
}

}  // namespace

int main(int argc, char** argv) {
  const int port = argc > 1 ? parse_port(argv[1]) : kDefaultPort;
  const std::string host = argc > 2 ? argv[2] : "127.0.0.1";
  if (argc > 3 || port < 0) {
    std::cerr << "usage: chat_server [port] [address]\n"
              << "Defaults: port " << kDefaultPort << ", address 127.0.0.1. "
              << "Port 0 picks a free port.\n";
    return 2;
  }

  try {
    ChatServer server(port, host);
    // Flushed so that a script reading our output through a pipe sees it now.
    std::cout << "listening on " << host << ":" << server.port() << std::endl;
    server.run();
  } catch (const std::exception& error) {
    std::cerr << "chat_server: " << error.what() << "\n";
    return 1;
  }
}
