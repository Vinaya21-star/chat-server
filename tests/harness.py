"""Starts the real server binary and talks to it over TCP."""

import os
import socket
import struct
import subprocess
import time

SERVER = os.environ["CHAT_SERVER"]
TIMEOUT = 10  # seconds; only reached when something is broken


class Server:
    def __init__(self, port=0, **popen_options):
        self.process = subprocess.Popen(
            [SERVER, str(port)], stdout=subprocess.PIPE, text=True, **popen_options
        )
        greeting = self.process.stdout.readline()
        self.host, port_text = greeting.split()[-1].split(":")
        self.port = int(port_text)

    def stop(self):
        """Fails if the server had already crashed, for example under ASan."""
        crashed = self.process.poll() is not None
        self.process.terminate()
        self.process.wait(TIMEOUT)
        self.process.stdout.close()
        assert not crashed, f"server died with status {self.process.returncode}"


class Client:
    def __init__(self, server):
        self.sock = socket.create_connection((server.host, server.port), TIMEOUT)
        self.buffer = b""

    def send(self, data):
        self.sock.sendall(data)

    def recv_line(self):
        """Returns the next line without its newline, or None at end of stream."""
        while b"\n" not in self.buffer:
            try:
                data = self.sock.recv(65536)
            except ConnectionResetError:
                return None
            if not data:
                return None
            self.buffer += data
        line, self.buffer = self.buffer.split(b"\n", 1)
        return line.decode()

    def close(self):
        self.sock.close()

    def reset(self):
        """Drops the connection without the normal goodbye (sends RST)."""
        no_linger = struct.pack("ii", 1, 0)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, no_linger)
        self.sock.close()

    def nick(self, name):
        """Takes a name and waits until the server has done it.

        NICK is silent when it works, so LIST serves as the confirmation.
        """
        self.send(f"NICK {name}\nLIST\n".encode())
        while not (reply := self.recv_line()).startswith("* users:"):
            assert not reply.startswith("ERR"), reply
        assert name in reply.split(), reply


def wait_until(condition):
    deadline = time.monotonic() + TIMEOUT
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)
