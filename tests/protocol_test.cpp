#include "protocol.h"

#include <gtest/gtest.h>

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
