"""Measures idle CPU use and the cost of the load test. Not part of ctest.

    CHAT_SERVER=build-release/chat_server python3 tests/benchmark.py
"""

import statistics
import time

from harness import Server
from load_test import join_all, run_load

CLIENTS = 100
MESSAGES = 100
IDLE_SECONDS = 60
LOAD_RUNS = 10


def measure_idle():
    server = Server()
    clients = join_all(server, CLIENTS)
    time.sleep(1)
    cpu, wakeups = server.cpu_seconds(), server.wakeups()
    time.sleep(IDLE_SECONDS)
    cpu, wakeups = server.cpu_seconds() - cpu, server.wakeups() - wakeups
    print(
        f"idle: {CLIENTS} clients, {IDLE_SECONDS} s: "
        f"{cpu * 1000:.3f} ms of CPU time, {wakeups} wakeups"
    )
    for client in clients:
        client.close()
    server.stop()


def measure_load():
    wall_times, cpu_times = [], []
    for _ in range(LOAD_RUNS):
        server = Server()
        clients = join_all(server, CLIENTS)
        cpu, start = server.cpu_seconds(), time.perf_counter()
        run_load(clients, MESSAGES)
        wall_times.append(time.perf_counter() - start)
        cpu_times.append(server.cpu_seconds() - cpu)
        for client in clients:
            client.close()
        server.stop()

    deliveries = CLIENTS * (CLIENTS - 1) * MESSAGES
    print(f"load: {CLIENTS} clients x {MESSAGES} messages = {deliveries} deliveries")
    for name, times in (("wall time", wall_times), ("server CPU", cpu_times)):
        print(
            f"  {name}: median {statistics.median(times):.3f} s, "
            f"min {min(times):.3f}, max {max(times):.3f} ({LOAD_RUNS} runs)"
        )


if __name__ == "__main__":
    measure_idle()
    measure_load()
