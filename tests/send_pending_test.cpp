#include "send_pending.h"

#include <gtest/gtest.h>
#include <sys/socket.h>

#include "unique_fd.h"

namespace {

class SendPending : public ::testing::Test {
 protected:
  void SetUp() override {
    int fds[2];
    ASSERT_EQ(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds), 0);
    sender_ = UniqueFd(fds[0]);
    receiver_ = UniqueFd(fds[1]);
  }

  // Everything that can be read right now.
  std::string receive() {
    std::string data;
    char chunk[4096];
    ssize_t received;
    while ((received = recv(receiver_.get(), chunk, sizeof chunk, 0)) > 0) {
      data.append(chunk, static_cast<std::size_t>(received));
    }
    return data;
  }

  UniqueFd sender_;
  UniqueFd receiver_;
};

}  // namespace

TEST_F(SendPending, SendsEverythingThatFits) {
  std::string out = "hello";
  EXPECT_TRUE(send_pending(sender_.get(), out));
  EXPECT_EQ(out, "");
  EXPECT_EQ(receive(), "hello");
}

TEST_F(SendPending, KeepsWhatAPartialSendLeavesOver) {
  std::string all;
  while (all.size() < 4'000'000) all += std::to_string(all.size()) + ' ';

  std::string out = all;
  EXPECT_TRUE(send_pending(sender_.get(), out));
  ASSERT_GT(out.size(), 0u);  // or this test doesn't test anything
  ASSERT_LT(out.size(), all.size());

  std::string received = receive();
  while (!out.empty()) {
    ASSERT_TRUE(send_pending(sender_.get(), out));
    received += receive();
  }
  EXPECT_TRUE(received == all);  // not EXPECT_EQ, which would print it all
}

TEST_F(SendPending, FullSocketIsNotAnError) {
  std::string out(4'000'000, 'x');
  std::size_t before;
  do {
    before = out.size();
    ASSERT_TRUE(send_pending(sender_.get(), out));
  } while (out.size() < before);
  EXPECT_GT(out.size(), 0u);
}

TEST_F(SendPending, ReportsAClosedConnection) {
  receiver_ = UniqueFd();
  std::string out = "hello";
  EXPECT_FALSE(send_pending(sender_.get(), out));  // and no SIGPIPE
}
