import subprocess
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


class EchoTest(ServerTest):
    def test_sends_back_what_it_receives(self):
        client = self.connect()
        client.send(b"hello\n")
        self.assertEqual(client.recv_line(), "hello")


if __name__ == "__main__":
    unittest.main()
