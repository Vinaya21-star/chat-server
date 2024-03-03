# Chat server

A TCP chat server in C++20 for Linux that handles many clients in one thread, using `poll` and non-blocking sockets.
Clients speak a small line-based protocol, so `nc` is enough to join.

## Build, run and test

```bash
cmake -B build -DASAN=ON && cmake --build build && ctest --test-dir build --output-on-failure
./build/chat_server            # 127.0.0.1:5555
./build/chat_server 0          # any free port; the chosen one is printed
nc 127.0.0.1 5555              # in another terminal: NICK asha, then MSG hello
```

The arguments are `[port] [address]`. There is no login and no encryption, so keep it on `127.0.0.1`.
The tests need Python 3 (standard library only) and read `/proc`.

## Protocol

One line per message, ending in `\n` or `\r\n`.

| Client sends | Server does |
|---|---|
| `NICK asha` | Sets or changes the name. Silent if it worked, otherwise `ERR name taken` or `ERR name must be ...` |
| `MSG hello` | Sends `asha: hello` to everyone else, or replies `ERR pick a name first` |
| `LIST` | Replies `* users: asha ben` |
| `QUIT` | Closes the connection |
| Anything else | Replies `ERR unknown command` |

Others see `* asha joined`, `* asha is now ash` and `* ash left`. A name can't contain `*`, so `MSG` can't fake these.

## Design

- **One `poll` loop.** Each pass accepts new clients, writes waiting output, does one `recv` per ready client, and
  finally removes closed clients. One `recv` per pass means a flood from one client can't starve the others.
- **Input buffer per client.** One `recv` may return half a line or several, so `extract_lines` takes out only complete ones.
- **Output buffer per client.** `send` may take only a part. `POLLOUT` is requested only while something is waiting,
  because a socket is nearly always writable and the loop would spin.
- **The client map never changes during a loop over it.** A broadcast only marks a client as closing. Removal happens
  after the pass, and starts over after each client, since announcing "left" can find another broken one.

Decisions the brief left open:

- **Who is in the room:** a client that has a name. Before that it gets no messages, but `LIST` works.
- **Line limit:** 1,024 bytes without the line ending, also for a line whose newline hasn't arrived. The client gets
  `ERR line too long`, then is disconnected.
- **Output limit:** 64 KB in the server's own buffer. Before dropping a client the server tries `send` once more, because
  with many talkers even a fast reader can pass 64 KB within one pass.
- **`QUIT` or a closed connection:** one last `send`; what the socket doesn't take is dropped. Waiting would let a client
  that never reads stay forever. Commands after `QUIT` are ignored.
- **Out of file descriptors:** a waiting connection would make `poll` return at once, forever. The server ignores the
  listening socket for a second, then tries again. Existing clients are served as usual.
- **Vanished clients:** TCP keepalive drops them after about 90 silent seconds.
- **Ctrl-C and `kill`:** they arrive through a `signalfd` in the same loop, and the server exits with status 0.

## Results

| Measurement | Result |
|---|---|
| 100 connected clients, nobody typing, 60 s | 0.000 ms of CPU time, 0 wakeups |
| 100 clients send 100 messages each (990,000 deliveries), wall time | median 0.186 s (0.173 to 0.191, 10 runs) |
| The same, CPU time of the server | median 0.104 s (0.095 to 0.115, 10 runs) |

Intel Core i7-14700HX (mixed performance and efficiency cores), Linux 7.3.8, g++ 16.2.1, `-DCMAKE_BUILD_TYPE=Release`
(`-O3 -DNDEBUG`), over loopback, with a desktop session running. All 100 clients are one Python process, so the wall time
includes its reading. To repeat it:

```bash
cmake -B build-release -DCMAKE_BUILD_TYPE=Release && cmake --build build-release
CHAT_SERVER=build-release/chat_server python3 tests/benchmark.py
```

The content and order of all 990,000 deliveries are checked by the `load_test` in `ctest`.

## Known limits

- Linux only (`accept4`, `signalfd`, `MSG_NOSIGNAL`). Not built or tested on macOS or WSL2. IPv4 only.
- The kernel's socket buffers come on top of the 64 KB. A client that never read was sent 2.7 MB
  before it was cut off (1.9 MB when it asked for a small receive buffer).
- A burst that a reader can't keep up with gets that reader disconnected; senders are never slowed down.
- A last reply can be lost if the client was still sending, because closing with unread input resets the connection.
- Message text is passed on as it is, including terminal control codes.
- `poll` and every broadcast look at each client, so the work per message grows with the number of clients. Tested with 100.
- Keepalive was checked through the kernel's timer only, not with a real network failure.
