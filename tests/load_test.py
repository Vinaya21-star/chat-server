"""100 clients send 100 messages each, all at the same time.

Every client must get every message of every other client, in the order in which
that client sent them.
"""

import selectors
import threading
import time
import unittest

from harness import TIMEOUT, Client, Server


def join_all(server, count):
    """Returns `count` clients with names, with all the join lines read."""
    clients = []
    for i in range(count):
        client = Client(server)
        client.nick(f"client{i}")
        clients.append(client)
    for i, client in enumerate(clients):
        for later in range(i + 1, count):
            assert client.recv_line() == f"* client{later} joined"
    return clients


def send_all(clients, messages):
    """One message per client in turn, so that all of them talk at once."""
    for number in range(messages):
        for client in clients:
            client.send(f"MSG message {number}\n".encode())


def receive_all(clients, lines_each):
    """Reads until every client has `lines_each` lines. Returns them per client."""
    received = [[] for _ in clients]
    missing = len(clients) * lines_each
    deadline = time.monotonic() + 6 * TIMEOUT
    with selectors.DefaultSelector() as selector:
        for index, client in enumerate(clients):
            selector.register(client.sock, selectors.EVENT_READ, index)
        while missing > 0:
            assert time.monotonic() < deadline, f"{missing} lines did not arrive"
            for key, _ in selector.select(TIMEOUT):
                client = clients[key.data]
                data = client.sock.recv(65536)
                assert data, f"client{key.data} was disconnected"
                *lines, client.buffer = (client.buffer + data).split(b"\n")
                received[key.data] += lines
                missing -= len(lines)
    return received


def run_load(clients, messages):
    sender = threading.Thread(target=send_all, args=(clients, messages))
    sender.start()
    received = receive_all(clients, (len(clients) - 1) * messages)
    sender.join()
    return received


class LoadTest(unittest.TestCase):
    CLIENTS = 100
    MESSAGES = 100

    def test_everyone_gets_everything_in_order(self):
        server = Server()
        self.addCleanup(server.stop)
        clients = join_all(server, self.CLIENTS)
        for client in clients:
            self.addCleanup(client.close)

        received = run_load(clients, self.MESSAGES)

        in_order = [b"message %d" % n for n in range(self.MESSAGES)]
        for me, lines in enumerate(received):
            by_sender = {}
            for line in lines:
                sender, text = line.split(b": ", 1)
                by_sender.setdefault(sender.decode(), []).append(text)
            # Every sender but the client itself, each complete and in order.
            others = {f"client{i}" for i in range(self.CLIENTS) if i != me}
            self.assertEqual(set(by_sender), others)
            for sender, texts in by_sender.items():
                self.assertEqual(texts, in_order, f"{sender} seen by client{me}")

        # Nobody got anything extra, and nobody was disconnected.
        for client in clients:
            client.send(b"LIST\n")
            names = client.recv_line().split()
            self.assertEqual(names[:2], ["*", "users:"])
            self.assertEqual(len(names) - 2, self.CLIENTS)


if __name__ == "__main__":
    unittest.main()
