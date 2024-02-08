#include "extract_lines.h"

#include <gtest/gtest.h>

using Lines = std::vector<std::string>;

TEST(ExtractLines, EmptyBufferHasNoLines) {
  std::string buffer;
  EXPECT_EQ(extract_lines(buffer), Lines{});
}

TEST(ExtractLines, KeepsHalfALine) {
  std::string buffer = "MSG hel";
  EXPECT_EQ(extract_lines(buffer), Lines{});
  EXPECT_EQ(buffer, "MSG hel");

  buffer += "lo\n";
  EXPECT_EQ(extract_lines(buffer), Lines{"MSG hello"});
  EXPECT_EQ(buffer, "");
}

TEST(ExtractLines, TakesSeveralLinesAndLeavesTheRest) {
  std::string buffer = "one\ntwo\nthr";
  EXPECT_EQ(extract_lines(buffer), (Lines{"one", "two"}));
  EXPECT_EQ(buffer, "thr");
}

TEST(ExtractLines, KeepsEmptyLines) {
  std::string buffer = "\n\na\n";
  EXPECT_EQ(extract_lines(buffer), (Lines{"", "", "a"}));
}

TEST(ExtractLines, DropsCarriageReturnBeforeNewline) {
  std::string buffer = "LIST\r\n\r\nQUIT\n";
  EXPECT_EQ(extract_lines(buffer), (Lines{"LIST", "", "QUIT"}));
}

TEST(ExtractLines, CarriageReturnSplitFromItsNewline) {
  std::string buffer = "LIST\r";
  EXPECT_EQ(extract_lines(buffer), Lines{});
  buffer += "\n";
  EXPECT_EQ(extract_lines(buffer), Lines{"LIST"});
}

TEST(ExtractLines, KeepsCarriageReturnInsideALine) {
  std::string buffer = "a\rb\n";
  EXPECT_EQ(extract_lines(buffer), Lines{"a\rb"});
}
