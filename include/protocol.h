#pragma once

#include <string_view>

// A name has 1 to 20 ASCII letters, digits or underscores.
bool is_valid_name(std::string_view name);
