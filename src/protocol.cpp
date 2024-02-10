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

bool is_valid_name(std::string_view name) {
  return !name.empty() && name.size() <= 20 &&
         std::ranges::all_of(name, is_name_char);
}
