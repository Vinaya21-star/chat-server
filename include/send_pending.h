#pragma once

#include <string>

// Sends as much of `out` as the non-blocking socket accepts now and removes
// that part from `out`. Returns false if the connection is broken.
bool send_pending(int fd, std::string& out);
