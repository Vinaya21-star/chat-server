#pragma once

#include <map>
#include <string>
#include <string_view>

#include "unique_fd.h"

struct Client {
  UniqueFd fd;
  std::string name;      // empty until the first successful NICK
  std::string in;        // received, not yet a full line
  std::string out;       // waiting to be sent
  bool closing = false;  // removed at the end of the current poll pass
};

// One thread serves everyone. Only accept_clients() and
// remove_closed_clients() change which clients are in the map, and neither runs
// while something else loops over it. Everything else marks a client as
// closing.
class ChatServer {
 public:
  // Starts listening. Port 0 lets the kernel pick a free port; port() tells
  // which one. Throws std::system_error if the address can't be used.
  explicit ChatServer(int port, const std::string& host = "127.0.0.1");

  int port() const;
  void run();  // returns after SIGINT or SIGTERM

 private:
  void accept_clients();
  void read_from(Client& client);
  void write_to(Client& client);
  void handle_line(Client& client, const std::string& line);
  void set_name(Client& client, const std::string& name);
  void list_names(Client& client);
  void reject_long_line(Client& client);
  void say(Client& client, const std::string& message);
  void broadcast(const Client& from, const std::string& line);
  // Only marks the client as closing if it has too much waiting, so this is
  // safe to call while looping over clients_.
  void queue_text(Client& client, std::string_view text);
  void remove_closed_clients();

  UniqueFd listen_fd_;
  UniqueFd signal_fd_;             // readable once we are told to stop
  bool accept_paused_ = false;     // out of descriptors or memory
  std::map<int, Client> clients_;  // key: the client's descriptor
};
