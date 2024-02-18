import socket
import subprocess
import time
import unittest

from harness import SERVER, Client, Server, kernel_backlog, wait_until


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        # A lambda because a test may replace self.server.
        self.addCleanup(lambda: self.server.stop())

    def connect(self, **options):
        client = Client(self.server, **options)
        self.addCleanup(client.close)
        return client

    def join(self, *names):
        """Returns one client per name, with all the join lines read."""
        clients = []
        for name in names:
            client = self.connect()
            client.nick(name)
            for earlier in clients:
                self.assertEqual(earlier.recv_line(), f"* {name} joined")
            clients.append(client)
        return clients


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
        client.nick("asha")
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
        client.send(b"LIST\n")
        self.assertTrue(client.recv_line().startswith("* users:"))

    def test_silent_client_does_not_block_others(self):
        silent = self.connect()
        silent.send(b"NICK a\nLI")
        first, second = self.connect(), self.connect()
        self.assert_works(second)
        self.assert_works(first)
        silent.send(b"ST\n")
        self.assertEqual(silent.recv_line(), "* users: a")

    def test_one_byte_at_a_time(self):
        client = self.connect()
        # Without NODELAY the kernel would glue the bytes together again.
        client.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for byte in b"NICK slow\r\nLIST\n":
            client.send(bytes([byte]))
            time.sleep(0.002)
        self.assertEqual(client.recv_line(), "* users: slow")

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
            victim.send(b"LIST\n" * 1000)
            victim.reset()
        self.assert_works(survivor)


class NameTest(ServerTest):
    def test_list_works_before_nick(self):
        client = self.connect()
        client.send(b"LIST\n")
        self.assertEqual(client.recv_line(), "* users:")

    def test_list_shows_everyone_with_a_name(self):
        self.connect().nick("asha")
        self.connect()  # never picks a name
        last = self.connect()
        last.nick("ben")
        last.send(b"LIST\n")
        self.assertCountEqual(last.recv_line().split(), ["*", "users:", "asha", "ben"])

    def test_name_taken(self):
        self.connect().nick("asha")
        client = self.connect()
        client.send(b"NICK asha\nLIST\n")
        self.assertEqual(client.recv_line(), "ERR name taken")
        self.assertEqual(client.recv_line(), "* users: asha")

    def test_own_name_again_is_fine(self):
        client = self.connect()
        client.nick("asha")
        client.nick("asha")

    def test_name_is_free_after_disconnect(self):
        for disconnect in (Client.close, Client.reset):
            first, second = self.connect(), self.connect()
            first.nick("asha")
            disconnect(first)
            wait_until(lambda: self.names_seen_by(second) == [])
            second.nick("asha")
            second.close()
            watcher = self.connect()
            wait_until(lambda: self.names_seen_by(watcher) == [])

    def names_seen_by(self, client):
        client.send(b"LIST\n")
        return client.recv_line().split()[2:]

    def test_bad_names(self):
        client = self.connect()
        for name in (b"", b"two words", b"x" * 21, b"a:b", b"\xff"):
            client.send(b"NICK " + name + b"\n")
            self.assertTrue(client.recv_line().startswith("ERR name must be"))

    def test_unknown_commands(self):
        client = self.connect()
        for line in (b"", b"HELLO", b"list", b"LIST all", b"NICK", b" LIST"):
            client.send(line + b"\n")
            self.assertEqual(client.recv_line(), "ERR unknown command")


class MessageTest(ServerTest):
    def test_reaches_everyone_else(self):
        asha, ben, cat = self.join("asha", "ben", "cat")
        asha.send(b"MSG hello\n")
        self.assertEqual(ben.recv_line(), "asha: hello")
        self.assertEqual(cat.recv_line(), "asha: hello")
        # The next thing asha gets is ben's answer, not a copy of "hello".
        ben.send(b"MSG hi\n")
        self.assertEqual(asha.recv_line(), "ben: hi")

    def test_keeps_the_text_as_it_is(self):
        asha, ben = self.join("asha", "ben")
        asha.send("MSG  two  spaces, caf\u00e9 \nMSG \n".encode())
        self.assertEqual(ben.recv_line(), "asha:  two  spaces, caf\u00e9 ")
        self.assertEqual(ben.recv_line(), "asha: ")

    def test_needs_a_name(self):
        client = self.connect()
        client.send(b"MSG hello\n")
        self.assertEqual(client.recv_line(), "ERR pick a name first")

    def test_client_without_a_name_is_not_in_the_room(self):
        asha = self.join("asha")[0]
        lurker = self.connect()
        lurker.send(b"LIST\n")
        lurker.recv_line()
        asha.send(b"MSG hello\nLIST\n")
        asha.recv_line()  # "hello" has been handled by now
        lurker.send(b"LIST\n")
        self.assertEqual(lurker.recv_line(), "* users: asha")


class AnnounceTest(ServerTest):
    def test_leaving_is_announced_however_it_happens(self):
        ways = {
            "quit": lambda client: client.send(b"QUIT\n"),
            "close": Client.close,
            "reset": Client.reset,
        }
        watcher = self.join("watcher")[0]
        for name, leave in ways.items():
            client = self.connect()
            client.nick(name)
            self.assertEqual(watcher.recv_line(), f"* {name} joined")
            leave(client)
            self.assertEqual(watcher.recv_line(), f"* {name} left")

    def test_rename(self):
        asha, ben = self.join("asha", "ben")
        asha.send(b"NICK asha\nNICK ash\nMSG hi\n")
        self.assertEqual(ben.recv_line(), "* asha is now ash")
        self.assertEqual(ben.recv_line(), "ash: hi")
        ben.nick("asha")  # the old name is free again

    def test_client_without_a_name_comes_and_goes_silently(self):
        asha, ben = self.join("asha", "ben")
        self.connect().close()
        ben.send(b"MSG hi\n")
        self.assertEqual(asha.recv_line(), "ben: hi")


class QuitTest(ServerTest):
    def test_closes_the_connection(self):
        client = self.connect()
        client.send(b"QUIT\n")
        self.assertIsNone(client.recv_line())

    def test_earlier_commands_still_count_and_later_ones_do_not(self):
        asha, ben = self.join("asha", "ben")
        asha.send(b"MSG bye\nLIST\nQUIT\nMSG ghost\n")
        self.assertIn("ben", asha.recv_line())
        self.assertIsNone(asha.recv_line())
        self.assertEqual(ben.recv_line(), "asha: bye")
        self.assertEqual(ben.recv_line(), "* asha left")
        ben.send(b"LIST\n")
        self.assertEqual(ben.recv_line(), "* users: ben")


class LineLimitTest(ServerTest):
    def setUp(self):
        super().setUp()
        self.asha, self.ben = self.join("asha", "ben")

    def test_longest_line_is_accepted(self):
        text = "x" * (1024 - len("MSG "))
        for ending in ("\n", "\r\n"):
            self.asha.send(f"MSG {text}{ending}".encode())
            self.assertEqual(self.ben.recv_line(), f"asha: {text}")

    def test_longest_line_split_inside_its_ending(self):
        text = "x" * (1024 - len("MSG "))
        self.asha.send(f"MSG {text}\r".encode())
        time.sleep(0.05)  # let the server see it without the "\n"
        self.asha.send(b"\n")
        self.assertEqual(self.ben.recv_line(), f"asha: {text}")

    def test_longer_line_disconnects(self):
        self.asha.send(b"MSG hi\nMSG " + b"x" * 1021 + b"\nMSG ghost\n")
        self.assertEqual(self.asha.recv_line(), "ERR line too long")
        self.assertIsNone(self.asha.recv_line())
        self.assertEqual(self.ben.recv_line(), "asha: hi")
        self.assertEqual(self.ben.recv_line(), "* asha left")

    def test_limit_applies_without_a_newline(self):
        self.asha.send(b"x" * 1024)
        time.sleep(0.05)
        self.ben.send(b"LIST\n")
        self.assertEqual(self.ben.recv_line(), "* users: asha ben")
        self.asha.send(b"x")
        self.assertEqual(self.asha.recv_line(), "ERR line too long")
        self.assertIsNone(self.asha.recv_line())
        self.assertEqual(self.ben.recv_line(), "* asha left")


class OutputTest(ServerTest):
    def fill_kernel_buffers(self, reader, talker, want_unsent):
        """talker talks until the server itself holds back data for reader.

        reader must not read. Returns the lines that reader should get.
        """
        expected = []
        total = 0
        while True:
            batch = [f"{len(expected) + i:06d}{'x' * 1000}" for i in range(8)]
            talker.send("".join(f"MSG {text}\n" for text in batch).encode())
            expected += [f"talker: {text}" for text in batch]
            total += sum(len(line) + 1 for line in expected[-len(batch) :])

            # What isn't in the kernel is still in the server's own buffer.
            # Without a full socket that drops to 0 almost at once.
            for _ in range(20):
                unsent = total - kernel_backlog(self.server, reader)
                if unsent <= 0:
                    break
                time.sleep(0.005)
            if unsent >= want_unsent:
                return expected

    def test_output_waits_for_a_full_socket(self):
        talker = self.connect()
        reader = self.connect(receive_buffer=4096)
        reader.nick("reader")
        talker.nick("talker")
        self.assertEqual(reader.recv_line(), "* talker joined")

        expected = self.fill_kernel_buffers(reader, talker, want_unsent=10_000)
        for line in expected:
            self.assertEqual(reader.recv_line(), line)
        # Both connections still work afterwards.
        reader.send(b"MSG got it\n")
        self.assertEqual(talker.recv_line(), "reader: got it")

    def test_quit_does_not_wait_for_a_client_that_never_reads(self):
        talker = self.connect()
        reader = self.connect(receive_buffer=4096)
        reader.nick("reader")
        talker.nick("talker")
        reader.recv_line()

        self.fill_kernel_buffers(reader, talker, want_unsent=10_000)
        reader.send(b"QUIT\n")
        self.assertEqual(talker.recv_line(), "* reader left")


if __name__ == "__main__":
    unittest.main()
