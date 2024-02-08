# Chat server

A TCP chat server in C++20 that handles many clients in one thread with `poll`.
Work in progress.

```bash
cmake -B build -DASAN=ON && cmake --build build && ctest --test-dir build --output-on-failure
```
