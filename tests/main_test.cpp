#include <gtest/gtest.h>

TEST(Setup, CompilesAsCpp20) { EXPECT_GE(__cplusplus, 202002L); }
