#include "protocol.h"

#include <algorithm>

namespace {

// Not std::isalnum: that depends on the locale, and is undefined for the
// negative char values that UTF-8 text contains.
bool is_name_char(char c) {
  return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
         (c >= '0' && c <= '9') || c == '_';
}

}  // namespace

bool is_partial_line_too_long(std::string_view partial) {
  // A last "\r" may turn out to be part of the line ending. Counting it would
  // make a line of exactly 1,024 bytes fail or pass depending on where TCP
  // happened to split it.
  if (partial.ends_with('\r')) partial.remove_suffix(1);
  return partial.size() > kMaxLine;
}

bool is_valid_name(std::string_view name) {
  return !name.empty() && name.size() <= 20 &&
         std::ranges::all_of(name, is_name_char);
}
