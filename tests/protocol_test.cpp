#include "protocol.h"

#include <gtest/gtest.h>

TEST(PartialLineLimit, CountsBytesWithoutTheLineEnding) {
  const std::string longest(kMaxLine, 'x');
  EXPECT_FALSE(is_partial_line_too_long(""));
  EXPECT_FALSE(is_partial_line_too_long(longest));
  EXPECT_TRUE(is_partial_line_too_long(longest + "x"));
  EXPECT_FALSE(is_partial_line_too_long(longest + "\r"));
  EXPECT_TRUE(is_partial_line_too_long(longest + "\rx"));
  EXPECT_TRUE(is_partial_line_too_long(longest + "\r\r"));
}

TEST(IsValidName, AcceptsLettersDigitsAndUnderscores) {
  EXPECT_TRUE(is_valid_name("a"));
  EXPECT_TRUE(is_valid_name("Asha_99"));
  EXPECT_TRUE(is_valid_name(std::string(20, 'x')));
}

TEST(IsValidName, RejectsWrongLength) {
  EXPECT_FALSE(is_valid_name(""));
  EXPECT_FALSE(is_valid_name(std::string(21, 'x')));
}

TEST(IsValidName, RejectsOtherCharacters) {
  EXPECT_FALSE(is_valid_name("two words"));
  EXPECT_FALSE(is_valid_name("a:"));
  EXPECT_FALSE(is_valid_name("*"));
  EXPECT_FALSE(is_valid_name("zo\u00eb"));
  EXPECT_FALSE(is_valid_name(std::string_view("a\0b", 3)));
}
