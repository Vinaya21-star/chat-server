#pragma once

#include <cstddef>
#include <string_view>

// The longest line in bytes, not counting its "\n" or "\r\n".
constexpr std::size_t kMaxLine = 1024;

// Whether a line that is still missing its "\n" is over the limit already.
bool is_partial_line_too_long(std::string_view partial);

// A name has 1 to 20 ASCII letters, digits or underscores.
bool is_valid_name(std::string_view name);
