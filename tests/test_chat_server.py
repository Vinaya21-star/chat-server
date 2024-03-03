import resource
import signal
import subprocess
import time
import unittest

from harness import SERVER, TIMEOUT, Client, Server, kernel_backlog, wait_until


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


    def assert_idle(self):
        """The server must sleep in poll, not go around the loop."""
        wakeups, cpu = self.server.wakeups(), self.server.cpu_seconds()
        time.sleep(1)
        self.assertLessEqual(self.server.wakeups() - wakeups, 2)
        self.assertLess(self.server.cpu_seconds() - cpu, 0.01)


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


class KeepaliveTest(ServerTest):
    def test_accepted_sockets_have_a_keepalive_timer(self):
        """Checks the kernel's timer only, not a real network failure."""
        client = self.connect()
        client.nick("asha")
        with open("/proc/net/tcp") as table:
            rows = [line.split() for line in table]
        ends = (f":{self.server.port:04X}", f":{client.sock.getsockname()[1]:04X}")
        timers = [r[5] for r in rows if (r[1][-5:], r[2][-5:]) == ends]
        # "02" is the keepalive timer, followed by the hex time left in 1/100 s.
        self.assertEqual(len(timers), 1)
        kind, time_left = timers[0].split(":")
        self.assertEqual(kind, "02")
        self.assertLessEqual(int(time_left, 16), 60 * 100)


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
    BATCH = 8  # lines
    LINE = 1000  # bytes that each line takes, with its newline

    def join_slow_reader(self, name):
        """A small receive buffer, so that it fills up sooner."""
        client = self.connect(receive_buffer=4096)
        client.nick(name)
        return client

    def send_batch(self, talker, name, batch_number):
        """Returns the lines that everyone else should get."""
        lines = []
        for i in range(self.BATCH):
            start = f"{name}: {batch_number}.{i} "
            lines.append(start + "x" * (self.LINE - 1 - len(start)))
        talker.send(
            "".join("MSG " + line.split(": ", 1)[1] + "\n" for line in lines).encode()
        )
        return lines

    def hear(self, client, count):
        """Reads `count` messages. Returns them and the notices in between."""
        messages, notices = [], []
        while len(messages) < count:
            line = client.recv_line()
            (notices if line.startswith("* ") else messages).append(line)
        return messages, notices

    def held_by_server(self, client, total, limit):
        """How much of `total` bytes sent to client is still in the server.

        That is what isn't in the kernel. New output is there only until the
        next send, so a result over the limit counts only if it lasts.
        """
        for _ in range(60):
            held = total - kernel_backlog(self.server, client)
            if held <= limit:
                break
            time.sleep(0.005)
        return held

    def talk_until_held(self, talker, reader, want):
        """Returns the lines the reader should get. It must not read meanwhile."""
        lines = []
        while self.held_by_server(reader, len(lines) * self.LINE, want) <= want:
            lines += self.send_batch(talker, "talker", len(lines) // self.BATCH)
        return lines

    def test_output_waits_for_a_full_socket(self):
        reader = self.join_slow_reader("reader")
        talker = self.join("talker")[0]
        self.assertEqual(reader.recv_line(), "* talker joined")

        lines = self.talk_until_held(talker, reader, want=10_000)
        for line in lines:
            self.assertEqual(reader.recv_line(), line)
        # Both connections still work afterwards.
        reader.send(b"MSG got it\n")
        self.assertEqual(talker.recv_line(), "reader: got it")

    def test_sleeps_while_output_waits_for_a_full_socket(self):
        reader = self.join_slow_reader("reader")
        talker = self.join("talker")[0]
        self.talk_until_held(talker, reader, want=10_000)
        self.assert_idle()

    def test_quit_does_not_wait_for_a_client_that_never_reads(self):
        reader = self.join_slow_reader("reader")
        talker = self.join("talker")[0]
        reader.recv_line()

        self.talk_until_held(talker, reader, want=10_000)
        reader.send(b"QUIT\n")
        self.assertEqual(talker.recv_line(), "* reader left")

    def test_never_reading_client_is_disconnected_at_64_kb(self):
        victim = self.join_slow_reader("victim")
        talker, listener = self.join("talker", "listener")
        victim.recv_line()
        victim.recv_line()

        total = held = batch_number = 0
        while True:
            lines = self.send_batch(talker, "talker", batch_number)
            batch_number += 1
            # The listener gets everything, in order, while the victim is stuck.
            heard, notices = self.hear(listener, len(lines))
            self.assertEqual(heard, lines)

            held_before = held
            total += len(lines) * self.LINE
            held = self.held_by_server(victim, total, 64 * 1024)
            if held > 64 * 1024 and not notices:
                notices = [listener.recv_line()]
            if notices:
                break

        self.assertEqual(notices, ["* victim left"])
        # It was cut off for having about 64 KB waiting, not much earlier.
        self.assertGreater(held_before, 64 * 1024 - 2 * self.BATCH * self.LINE)

    def test_nothing_from_a_client_after_it_was_dropped(self):
        """It is dropped and its own message is read in the same pass."""
        talkers = self.join(*(f"talker{i}" for i in range(20)))
        listener = self.connect()
        listener.nick("listener")
        # Connected last, so the server gets to it after all the talkers.
        victim = self.join_slow_reader("victim")
        self.assertEqual(listener.recv_line(), "* victim joined")

        for round_number in range(1000):
            self.server.pause()
            for talker in talkers:
                talker.send((b"MSG " + b"x" * 995 + b"\n") * 4)  # one recv
            victim.send(b"MSG round %d\n" % round_number)
            self.server.resume()

            for _ in range(4 * len(talkers)):
                # "* victim left" here means that the previous round had both.
                self.assertRegex(listener.recv_line()[:20], "^talker")
            line = listener.recv_line()
            if line == "* victim left":
                return
            self.assertEqual(line, f"victim: round {round_number}")
        self.fail("the victim was never dropped")

    def test_clients_over_the_limit_in_the_same_broadcast(self):
        """The server must not remove clients while it loops over them."""
        # Healthy clients before, between and after the ones that get dropped,
        # because the server goes through them in the order they connected.
        victims, listeners = [], []
        talker = self.join("talker")[0]
        for i in range(4):
            listeners.append(self.connect())
            listeners[-1].nick(f"listener{i}")
            victims.append(self.join_slow_reader(f"victim{i}"))
        listeners.append(self.connect())
        listeners[-1].nick("last")

        left = [set() for _ in listeners]
        batch_number = 0
        while any(len(names) < len(victims) for names in left):
            lines = self.send_batch(talker, "talker", batch_number)
            batch_number += 1
            for listener, names in zip(listeners, left):
                heard, notices = self.hear(listener, len(lines))
                self.assertEqual(heard, lines)
                names.update(n for n in notices if n.endswith(" left"))
        for names in left:
            self.assertEqual(names, {f"* victim{i} left" for i in range(4)})

    def test_fast_reader_survives_a_burst_over_the_limit(self):
        """20 clients talk in the same pass: 80 KB for each of the others."""
        talkers = self.join(*(f"talker{i}" for i in range(20)))
        reader = self.connect()
        reader.nick("reader")
        self.server.pause()
        expected = []
        for i, talker in enumerate(talkers):
            expected += self.send_batch(talker, f"talker{i}", 0)
        self.server.resume()

        heard, _ = self.hear(reader, len(expected))
        self.assertCountEqual(heard, expected)


class DescriptorLimitTest(ServerTest):
    def test_waits_without_spinning_when_out_of_descriptors(self):
        # 11 descriptors: the 3 standard ones, 2 for listening and signals, 6 clients.
        resource.prlimit(self.server.process.pid, resource.RLIMIT_NOFILE, (11, 11))
        first, second, *_ = self.join(*(f"client{i}" for i in range(6)))
        # The kernel completes the connection, but the server can't accept it.
        waiting = self.connect()
        waiting.send(b"LIST\n")

        before = self.server.cpu_seconds()
        waiting.sock.settimeout(1.5)
        with self.assertRaises(TimeoutError):
            waiting.recv_line()
        self.assertLess(self.server.cpu_seconds() - before, 0.1)

        first.send(b"MSG still here\n")
        self.assertEqual(second.recv_line(), "client0: still here")

        first.close()
        waiting.sock.settimeout(TIMEOUT)
        self.assertEqual(
            waiting.recv_line(), "* users: client1 client2 client3 client4 client5"
        )


class IdleTest(ServerTest):
    def test_sleeps_when_nobody_is_typing(self):
        clients = [self.connect() for _ in range(100)]
        for i, client in enumerate(clients):
            client.nick(f"client{i}")
        clients[0].send(b"MSG half a li")
        time.sleep(0.1)
        self.assert_idle()


class ShutdownTest(ServerTest):
    def test_stop_signals(self):
        for stop_signal in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(stop_signal=stop_signal):
                server = Server()
                client = Client(server)
                self.addCleanup(client.close)
                client.nick("asha")
                server.process.send_signal(stop_signal)
                self.assertEqual(server.process.wait(TIMEOUT), 0)
                server.process.stdout.close()
                self.assertIsNone(client.recv_line())


if __name__ == "__main__":
    unittest.main()
