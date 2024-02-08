#include "extract_lines.h"

std::vector<std::string> extract_lines(std::string& buffer) {
  std::vector<std::string> lines;
  std::size_t start = 0;
  std::size_t newline;
  while ((newline = buffer.find('\n', start)) != std::string::npos) {
    std::string line = buffer.substr(start, newline - start);
    if (line.ends_with('\r')) line.pop_back();
    lines.push_back(std::move(line));
    start = newline + 1;
  }
  // Erase once at the end: erasing per line would move the rest every time.
  buffer.erase(0, start);
  return lines;
}
