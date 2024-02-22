cmake_minimum_required(VERSION 3.20)
project(chat_server CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
add_compile_options(-Wall -Wextra -Wpedantic)

option(ASAN "Address and undefined behaviour checks" OFF)
if(ASAN)
  # Without no-sanitize-recover, undefined behaviour only prints a message and
  # the tests would still pass.
  add_compile_options(-fsanitize=address,undefined -fno-sanitize-recover=all -g)
  add_link_options(-fsanitize=address,undefined)
endif()

include(FetchContent)
FetchContent_Declare(googletest
  GIT_REPOSITORY https://github.com/google/googletest.git
  GIT_TAG v1.14.0)
FetchContent_MakeAvailable(googletest)

add_executable(chat_server
  src/main.cpp src/chat_server.cpp src/extract_lines.cpp src/protocol.cpp
  src/send_pending.cpp)
target_include_directories(chat_server PRIVATE include)

enable_testing()
add_executable(tests
  tests/extract_lines_test.cpp src/extract_lines.cpp
  tests/protocol_test.cpp src/protocol.cpp
  tests/send_pending_test.cpp src/send_pending.cpp)
target_include_directories(tests PRIVATE include)
target_link_libraries(tests PRIVATE GTest::gtest_main)
include(GoogleTest)
gtest_discover_tests(tests)

# These tests start the real server and talk to it over TCP.
find_package(Python3 REQUIRED COMPONENTS Interpreter)
add_test(NAME server_tests
  COMMAND Python3::Interpreter ${CMAKE_SOURCE_DIR}/tests/test_chat_server.py -v)
add_test(NAME load_test
  COMMAND Python3::Interpreter ${CMAKE_SOURCE_DIR}/tests/load_test.py -v)
set_tests_properties(server_tests load_test PROPERTIES TIMEOUT 120
  ENVIRONMENT "CHAT_SERVER=$<TARGET_FILE:chat_server>;PYTHONDONTWRITEBYTECODE=1")
