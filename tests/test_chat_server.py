import socket
import subprocess
import time
import unittest

from harness import SERVER, Client, Server


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        # A lambda because a test may replace self.server.
        self.addCleanup(lambda: self.server.stop())

    def connect(self):
        client = Client(self.server)
        self.addCleanup(client.close)
        return client


class ListenTest(ServerTest):
    def test_binds_loopback_only_by_default(self):
        self.assertEqual(self.server.host, "127.0.0.1")
        # The kernel's own table, so a wrong greeting can't hide a wrong bind.
        # 0100007F is 127.0.0.1 and state 0A is LISTEN.
        with open("/proc/net/tcp") as table:
            rows = [line.split() for line in table]
        port = f"{self.server.port:04X}"
        listening = [r[1] for r in rows if r[3] == "0A" and r[1].endswith(":" + port)]
        self.assertEqual(listening, [f"0100007F:{port}"])

    def test_restart_on_the_same_port(self):
        client = self.connect()
        client.send(b"x\n")
        client.recv_line()
        # The server closes first, so its side goes to TIME_WAIT.
        self.server.process.kill()
        self.server.process.wait()
        self.server.process.stdout.close()
        client.close()
        self.server = Server(port=self.server.port)

    def test_rejects_bad_arguments(self):
        for arguments in (["abc"], ["-1"], ["65536"], ["80x"], ["0", "nowhere"]):
            with self.subTest(arguments=arguments):
                result = subprocess.run([SERVER, *arguments], capture_output=True)
                self.assertIn(result.returncode, (1, 2))
                self.assertTrue(result.stderr)


class ConnectionTest(ServerTest):
    def assert_works(self, client):
        client.send(b"hello\n")
        self.assertEqual(client.recv_line(), "hello")

    def test_silent_client_does_not_block_others(self):
        silent = self.connect()
        silent.send(b"half a li")
        first, second = self.connect(), self.connect()
        self.assert_works(second)
        self.assert_works(first)
        silent.send(b"ne\n")
        self.assertEqual(silent.recv_line(), "half a line")

    def test_one_byte_at_a_time(self):
        client = self.connect()
        # Without NODELAY the kernel would glue the bytes together again.
        client.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for byte in b"one\r\ntwo\n":
            client.send(bytes([byte]))
            time.sleep(0.002)
        self.assertEqual(client.recv_line(), "one")
        self.assertEqual(client.recv_line(), "two")

    def test_abrupt_disconnect(self):
        victim, survivor = self.connect(), self.connect()
        self.assert_works(victim)
        victim.reset()
        self.assert_works(survivor)

    def test_disconnect_with_replies_on_the_way(self):
        """The server writes to a connection that is already gone."""
        survivor = self.connect()
        for _ in range(20):
            victim = self.connect()
            victim.send(b"x\n" * 1000)
            victim.reset()
        self.assert_works(survivor)


if __name__ == "__main__":
    unittest.main()
