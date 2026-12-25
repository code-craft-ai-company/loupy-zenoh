#!/usr/bin/env python3
"""The programs of this port against Eclipse Zenoh 1.10.2 (pip install eclipse-zenoh==1.10.2): each test runs with Zenoh's
router and with Loup's (build/zenohd). Build first: tools/build.sh. Run: python3 tests/interop/interop.py [test]..."""
import pathlib
import signal
import socket
import subprocess
import threading
import time
import unittest

import zenoh

BUILD = pathlib.Path(__file__).resolve().parent.parent.parent / "build"


def config(mode, **more):
    c = zenoh.Config()
    c.insert_json5("mode", '"%s"' % mode)
    c.insert_json5("scouting/multicast/enabled", "false")
    for key, value in more.items():
        c.insert_json5(key.replace("_", "/", 1), value)
    return c


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def eventually(check, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.02)
    return bool(check())


class Program:
    """A program that is running, with the lines that it has printed."""

    def __init__(self, *args):
        self.process = subprocess.Popen([str(BUILD / args[0]), *args[1:]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.lines = []
        self.thread = threading.Thread(target=self._read)
        self.thread.start()

    def _read(self):
        for line in self.process.stdout:
            self.lines.append(line.rstrip("\n"))

    def has(self, text):
        return eventually(lambda: any(text in line for line in self.lines))

    def end(self, seconds=15):
        try:
            code = self.process.wait(seconds)
        finally:
            self.stop()
        return code, self.lines

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.thread.join()
        self.process.stdout.close()


class WithRouter:
    """The tests; the two classes below say whose router it is."""

    def setUp(self):
        self.port = free_port()
        self.locator = "tcp/127.0.0.1:%d" % self.port
        self.start_router()

    def client(self):
        s = zenoh.open(config("client", connect_endpoints='["%s"]' % self.locator))
        self.addCleanup(s.close)
        return s

    def program(self, *args):
        p = Program(*args)
        self.addCleanup(p.stop)
        return p

    def collected(self, session, key):
        got = []
        self.keep = session.declare_subscriber(key, lambda s: got.append(s))
        time.sleep(0.2)
        return got

    def test_loup_puts(self):
        got = self.collected(self.client(), "demo/**")
        for value in ("héllo", "x" * 100000):
            self.assertEqual(self.program("z_put", "demo/a", value, self.locator).end()[0], 0)
        self.assertTrue(eventually(lambda: len(got) == 2))
        self.assertEqual([s.payload.to_string() for s in got], ["héllo", "x" * 100000])
        self.assertEqual(str(got[0].key_expr), "demo/a")
        self.assertEqual(got[0].encoding, zenoh.Encoding.TEXT_PLAIN)
        self.assertIsNotNone(got[0].timestamp)

    def test_loup_subscribes(self):
        p = self.program("z_sub", "demo/**", self.locator, "4")
        self.assertTrue(p.has("Declared"))
        time.sleep(0.2)
        s = self.client()
        s.put("demo/1", "one")
        s.put("other", "not wanted")
        s.put("demo/large", "y" * 3000000)
        s.delete("demo/1")
        s.put("demo/background", "low", priority=zenoh.Priority.BACKGROUND)
        code, lines = p.end()
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], ">> [Subscriber] Received PUT ('demo/1': 'one')")
        self.assertIn("y" * 3000000, lines[2])
        self.assertEqual(lines[3:], [">> [Subscriber] Received DELETE ('demo/1': '')",
                                     ">> [Subscriber] Received PUT ('demo/background': 'low')"])

    def test_loup_asks(self):
        asked = []

        def answer(q):
            asked.append(str(q.selector))
            q.reply("q/1", "one")
            q.reply("q/2", "two")
            q.reply_err("bad")

        s = self.client()
        keep = s.declare_queryable("q/**", answer)
        time.sleep(0.2)
        code, lines = self.program("z_get", "q/**?p=1", self.locator).end()
        self.assertEqual(code, 0)
        self.assertEqual(sorted(lines[1:]), [">> Received ('q/1': 'one')", ">> Received ('q/2': 'two')", ">> Received (ERROR: 'bad')"])
        self.assertEqual(asked, ["q/**?p=1"])

    def test_nobody_answers_loup(self):
        begun = time.time()
        code, lines = self.program("z_get", "nobody", self.locator).end()
        self.assertEqual((code, len(lines)), (0, 1))
        self.assertLess(time.time() - begun, 2)

    def test_an_answer_that_does_not_end(self):
        held = []
        s = self.client()
        keep = s.declare_queryable("slow", held.append)
        time.sleep(0.2)
        code, lines = self.program("z_get", "slow", self.locator, "700").end()
        self.assertEqual(code, 0)
        self.assertIn(">> Received (ERROR: 'Timeout')", lines)

    def test_loup_answers(self):
        p = self.program("z_queryable", "demo/q", "me", self.locator, "2")
        self.assertTrue(p.has("Declared"))
        time.sleep(0.2)
        s = self.client()
        for selector in ("demo/*?a=b", "demo/q"):
            replies = list(s.get(selector, timeout=5))
            self.assertEqual([r.ok.payload.to_string() for r in replies], ["me"])
        code, lines = p.end()
        self.assertEqual(code, 0)
        self.assertIn(">> [Queryable ] Received Query 'demo/*?a=b'", lines)

    def test_liveliness(self):
        s = self.client()
        seen = []
        keep = s.liveliness().declare_subscriber("group/**", lambda x: seen.append((str(x.key_expr), x.kind == zenoh.SampleKind.PUT)))
        watch = self.program("z_liveliness", "sub", "group/**", self.locator)
        self.assertTrue(watch.has("Declared"))
        p = self.program("z_liveliness", "token", "group/loup", self.locator)
        self.assertTrue(eventually(lambda: seen == [("group/loup", True)]))
        self.assertEqual([str(r.ok.key_expr) for r in s.liveliness().get("group/**")], ["group/loup"])
        token = s.liveliness().declare_token("group/python")
        self.assertTrue(watch.has(">> New alive token ('group/python')"))
        code, lines = self.program("z_liveliness", "get", "group/*", self.locator).end()
        self.assertEqual(sorted(lines), [">> Alive token ('group/loup')", ">> Alive token ('group/python')"])
        p.stop()
        self.assertTrue(eventually(lambda: ("group/loup", False) in seen))
        self.assertTrue(watch.has(">> Dropped token ('group/loup')"))
        token.undeclare()
        self.assertTrue(watch.has(">> Dropped token ('group/python')"))

    def test_python_through_the_router(self):
        a, b = self.client(), self.client()
        got = self.collected(a, "t/**")
        publisher = b.declare_publisher("t/x", congestion_control=zenoh.CongestionControl.BLOCK)
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        for i in range(20000):
            publisher.put(str(i))
        self.assertTrue(eventually(lambda: len(got) == 20000))
        self.assertEqual([s.payload.to_string() for s in got], [str(i) for i in range(20000)])
        self.keep.undeclare()
        self.assertTrue(eventually(lambda: not publisher.matching_status.matching))

    def test_two_loup_sessions(self):
        code, lines = self.program("two_sessions", self.locator).end(30)
        self.assertEqual((code, lines[-1]), (0, "ok"), lines)

    def test_query_targets(self):
        a, b, c = self.client(), self.client(), self.client()
        one = a.declare_queryable("k/**", lambda q: q.reply("k/a", "a"), complete=True)
        two = b.declare_queryable("k/b", lambda q: q.reply("k/b", "b"))
        time.sleep(0.3)

        def ask(target):
            return sorted(r.ok.payload.to_string() for r in c.get("k/*", target=target, timeout=3))

        self.assertEqual(ask(zenoh.QueryTarget.BEST_MATCHING), ["a"])
        self.assertEqual(ask(zenoh.QueryTarget.ALL), ["a", "b"])
        self.assertEqual(ask(zenoh.QueryTarget.ALL_COMPLETE), ["a"])

    def test_the_router_comes_back(self):
        p = self.program("z_sub", "demo/**", self.locator, "2")
        self.assertTrue(p.has("Declared"))
        time.sleep(0.3)
        self.client().put("demo/1", "before")
        self.assertTrue(p.has("before"))
        self.stop_router()
        time.sleep(0.5)
        self.start_router()
        s = self.client()
        publisher = s.declare_publisher("demo/2")
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        publisher.put("after")
        code, lines = p.end()
        self.assertEqual(code, 0)
        self.assertIn("after", lines[-1])


class WithZenohsRouter(WithRouter, unittest.TestCase):
    def start_router(self):
        self.router = zenoh.open(config("router", listen_endpoints='["%s"]' % self.locator))
        self.addCleanup(self.stop_router)

    def stop_router(self):
        self.router.close()


class WithLoupsRouter(WithRouter, unittest.TestCase):
    def start_router(self):
        self.router = Program("zenohd", "-l", self.locator)
        self.addCleanup(self.stop_router)
        self.assertTrue(self.router.has("listening on"))

    def stop_router(self):
        self.router.stop()

    def test_peers_are_refused(self):
        c = config("peer", connect_endpoints='["%s"]' % self.locator, listen_endpoints="[]")
        c.insert_json5("connect/timeout_ms", "500")
        c.insert_json5("connect/exit_on_failure", "false")
        s = zenoh.open(c)
        self.addCleanup(s.close)
        self.assertTrue(self.router.has("refused peer"))
        self.assertEqual(list(s.info.routers_zid()), [])

    def test_an_id_that_is_there_already(self):
        open_ = lambda: zenoh.open(config("client", id='"a1b2"', connect_endpoints='["%s"]' % self.locator, **{"connect_timeout_ms": "700"}))
        first = open_()
        with self.assertRaisesRegex(zenoh.ZError, "Unable to connect"):
            open_().close()
        first.close()
        self.assertTrue(self.router.has("closed by the other side"))
        time.sleep(0.2)
        open_().close()

    def test_garbage_and_silence(self):
        keep = []
        for data in (b"GET / HTTP/1.1\r\n\r\n", b"\xff\xff", b"\x00\x00", b"\x01\x00\x41", b"", bytes(range(256)) * 300):
            k = socket.create_connection(("127.0.0.1", self.port))
            keep.append(k)
            try:
                k.sendall(data)
            except OSError:
                pass
        time.sleep(0.3)
        a, b = self.client(), self.client()
        got = self.collected(a, "still/**")
        b.put("still/here", "yes")
        self.assertTrue(eventually(lambda: len(got) == 1))
        # a connection that says nothing is closed in time
        keep[4].settimeout(15)
        self.assertEqual(keep[4].recv(10)[2:3], b"\x03")
        for k in keep:
            k.close()

    def test_a_subscriber_that_takes_nothing_is_given_up(self):
        """Who publishes with \"block\" does not wait for it for ever."""
        p = self.program("z_sub", "s/**", self.locator)
        self.assertTrue(p.has("Declared"))
        good = self.collected(self.client(), "s/**")
        p.process.send_signal(signal.SIGSTOP)
        s = self.client()
        publisher = s.declare_publisher("s/x", congestion_control=zenoh.CongestionControl.BLOCK)
        for i in range(400):
            publisher.put(b"z" * 100000)
        self.assertTrue(eventually(lambda: len(good) == 400, 20))
        self.assertTrue(self.router.has("given up"))
        p.process.send_signal(signal.SIGCONT)
        self.assertTrue(eventually(lambda: p.process.poll() is not None or sum("client" in x for x in self.router.lines) > 3))


if __name__ == "__main__":
    unittest.main(verbosity=2)
