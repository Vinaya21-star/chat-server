"""Starts the real server binary and talks to it over TCP."""

import os
import signal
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

    def cpu_seconds(self):
        """CPU time used so far, from the kernel's scheduler (in nanoseconds)."""
        with open(f"/proc/{self.process.pid}/schedstat") as stats:
            return int(stats.read().split()[0]) / 1e9

    def wakeups(self):
        """How often the server has gone to sleep so far, so also woken up."""
        with open(f"/proc/{self.process.pid}/status") as status:
            for line in status:
                if line.startswith("voluntary_ctxt_switches:"):
                    return int(line.split()[1])

    def pause(self):
        """Whatever clients send until resume() is read in a single poll pass."""
        self.process.send_signal(signal.SIGSTOP)
        wait_until(self._is_stopped)

    def _is_stopped(self):
        with open(f"/proc/{self.process.pid}/stat") as stat:
            return stat.read().rsplit(")", 1)[1].split()[0] == "T"

    def resume(self):
        self.process.send_signal(signal.SIGCONT)

    def stop(self):
        """Fails unless the server ran until now and then exited cleanly.

        A sanitizer finding, including a leak found at exit, gives another status.
        """
        running = self.process.poll() is None
        self.process.terminate()
        try:
            status = self.process.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            self.process.kill()  # leave nothing running behind
            status = self.process.wait()
        self.process.stdout.close()
        assert running and status == 0, f"server exited with status {status}"


class Client:
    def __init__(self, server, receive_buffer=None):
        self.sock = socket.socket()
        self.sock.settimeout(TIMEOUT)
        if receive_buffer:
            # Only works before connecting. A small buffer fills up sooner.
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, receive_buffer)
        self.sock.connect((server.host, server.port))
        # Send at once. Otherwise the kernel may hold back small writes and glue
        # them together, and the tests couldn't tell what arrives when.
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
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


def kernel_backlog(server, client):
    """Bytes from server to client that the kernel holds, on both sides.

    A row of /proc/net/tcp has the local address, the remote address, the state
    and "tx_queue:rx_queue", with ports and sizes in hex.
    """
    client_port = client.sock.getsockname()[1]
    held = 0
    with open("/proc/net/tcp") as table:
        next(table)
        for row in table:
            _, local, remote, _, queues, *_ = row.split()
            ports = tuple(int(address.split(":")[1], 16) for address in (local, remote))
            tx_queue, rx_queue = (int(size, 16) for size in queues.split(":"))
            if ports == (server.port, client_port):
                held += tx_queue
            elif ports == (client_port, server.port):
                held += rx_queue
    return held


def wait_until(condition):
    deadline = time.monotonic() + TIMEOUT
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)
