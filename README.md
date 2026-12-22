# TCP Chat Server

A local C++ chat room for experimenting with sockets. Multiple terminals can connect, pick names, and send messages.

## Run it

Use a C++20 compiler and CMake 3.20 or newer. The first build fetches GoogleTest.

```bash
cmake -S . -B build
cmake --build build
ctest --test-dir build --output-on-failure
```

On Linux, start the server, then run `nc 127.0.0.1 5555` in two other terminals. Type `NICK alice` in one and `NICK bob` in the other. Send `MSG hello`, then try `LIST` and `QUIT`. The integration tests use Python 3.

```bash
./build/chat_server
```

## How it works

Start with [extract_lines.cpp](src/extract_lines.cpp). TCP gives the program a stream of bytes, so it buffers data until it has a whole line. The loop in [chat_server.cpp](src/chat_server.cpp) uses `poll` to see which sockets are ready, and sends messages to the other named clients.

## Try changing it

Send several commands in one paste, then send another one a few characters at a time. Follow how the server decides when a command is complete.

## Scope

Run it on localhost for the exercise. The protocol is plain text and has no authentication.
