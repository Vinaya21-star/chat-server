#pragma once

#include <string>
#include <vector>

// Takes complete lines out of the buffer and leaves any partial line behind.
// Lines come back without their "\n" or "\r\n" ending.
std::vector<std::string> extract_lines(std::string& buffer);
