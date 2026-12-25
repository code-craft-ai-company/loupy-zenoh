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
        c.insert_json5(key.replace("_", "/", 2 if key.startswith("scouting") else 1), value)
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
        self.router = Program("zenohd", "--no-multicast-scouting", "-l", self.locator)
        self.addCleanup(self.stop_router)
        self.assertTrue(self.router.has("listening on"))

    def stop_router(self):
        self.router.stop()

    def test_what_went_through_is_forgotten(self):
        """The router's memory does not grow with each message."""
        def memory():
            with open("/proc/%d/status" % self.router.process.pid) as f:
                return [int(l.split()[1]) for l in f if l.startswith("VmRSS")][0]
        got = []
        a, b = self.client(), self.client()
        kept = a.declare_subscriber("m", lambda s: got.append(1))
        publisher = b.declare_publisher("m", congestion_control=zenoh.CongestionControl.BLOCK)
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        sizes = []
        for n in (1000, 5000):
            for i in range(n):
                publisher.put(b"x" * 10000)
            self.assertTrue(eventually(lambda: len(got) == n))
            got.clear()
            sizes.append(memory())
        # (50 MB went through in between)
        self.assertLess(sizes[1] - sizes[0], 10000)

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


class Network:
    """Several routers and peers. `kinds` says whose the routers are, in turn: L for Loup's, Z for Zenoh's."""

    def setUp(self):
        self.routers = {}
        self.connected = {}
        self.kept = []

    def program(self, *args):
        p = Program(*args)
        self.addCleanup(p.stop)
        return p

    def locator(self, n):
        if n not in self.connected:
            self.connected[n] = "tcp/127.0.0.1:%d" % free_port()
        return self.connected[n]

    def router(self, n, *to):
        """Router n, from 1, which connects to others."""
        kind = self.kinds[(n - 1) % len(self.kinds)]
        if kind == "L":
            args = [x for t in to for x in ("-e", self.locator(t))]
            r = Program("zenohd", "--no-multicast-scouting", "-l", self.locator(n), "-i", "%x" % (0x10 + n), *args)
            self.routers[n] = r
            self.addCleanup(r.stop)
            self.assertTrue(r.has("listening on"))
        else:
            r = zenoh.open(config("router", id='"%x"' % (0x10 + n), listen_endpoints='["%s"]' % self.locator(n),
                                  connect_endpoints="[%s]" % ",".join('"%s"' % self.locator(t) for t in to),
                                  connect_timeout_ms="-1", connect_exit_on_failure="false"))
            self.routers[n] = r
            self.addCleanup(r.close)

    def end(self, n):
        r = self.routers.pop(n)
        r.stop() if isinstance(r, Program) else r.close()

    def open(self, mode, *to, **more):
        s = zenoh.open(config(mode, connect_endpoints="[%s]" % ",".join('"%s"' % self.locator(t) for t in to), **more))
        self.addCleanup(s.close)
        return s

    def client(self, n):
        return self.open("client", n)

    def peer(self, *to):
        return self.open("peer", *to, listen_endpoints='["tcp/127.0.0.1:0"]')

    def subscribed(self, session, key):
        got = []
        self.kept.append(session.declare_subscriber(key, lambda s: got.append(s.payload.to_string())))
        return got

    def reaches(self, session, key, got):
        """Put until it comes, as it takes a while until all is known everywhere; then there must be one of each."""
        def once():
            session.put(key, "probe")
            time.sleep(0.05)
            return "probe" in got
        self.assertTrue(eventually(once), self.log())
        time.sleep(0.3)
        got.clear()

    def log(self):
        return {n: r.lines for n, r in self.routers.items() if isinstance(r, Program)}

    def test_a_chain(self):
        self.router(1)
        self.router(2, 1)
        self.router(3, 2)
        ends = {n: self.client(n) for n in (1, 2, 3)}
        got = {n: self.subscribed(ends[n], "k/**") for n in (1, 3)}
        for a in (1, 2, 3):
            for b in (1, 3):
                self.reaches(ends[a], "k/%d" % a, got[b])
        time.sleep(0.3)
        for g in got.values():
            g.clear()
        for i in range(2000):
            ends[2].put("k/2", "%d" % i, congestion_control=zenoh.CongestionControl.BLOCK)
        ends[1].put("k/large", "x" * 2000000)
        for g in got.values():
            self.assertTrue(eventually(lambda: len(g) == 2001), len(g))
            self.assertEqual(sorted(g, key=len)[:10], [str(i) for i in range(10)])
        # who publishes is told whether there is anybody
        publisher = ends[1].declare_publisher("far/x")
        self.assertFalse(publisher.matching_status.matching)
        far = ends[3].declare_subscriber("far/*", lambda s: None)
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        far.undeclare()
        self.assertTrue(eventually(lambda: not publisher.matching_status.matching))

    def test_queries_across_a_chain(self):
        self.router(1)
        self.router(2, 1)
        self.router(3, 2)
        ends = {n: self.client(n) for n in (1, 2, 3)}
        self.kept.append(ends[3].declare_queryable("q/**", lambda q: (q.reply("q/3", "three"), q.reply_err("bad")), complete=True))
        self.kept.append(ends[2].declare_queryable("q/2", lambda q: q.reply("q/2", "two")))

        def ask(n, target):
            return sorted(r.ok.payload.to_string() if r.ok else r.err.payload.to_string() for r in ends[n].get("q/*?x=1", target=target, timeout=5))

        self.assertTrue(eventually(lambda: ask(1, zenoh.QueryTarget.ALL) == ["bad", "three", "two"]), self.log())
        self.assertEqual(ask(2, zenoh.QueryTarget.ALL), ["bad", "three", "two"])
        self.assertEqual(ask(3, zenoh.QueryTarget.ALL), ["bad", "three", "two"])
        self.assertEqual(ask(1, zenoh.QueryTarget.ALL_COMPLETE), ["bad", "three"])
        begun = time.time()
        self.assertEqual(list(ends[1].get("nobody", timeout=5)), [])
        self.assertLess(time.time() - begun, 1)

    def test_liveliness_across_a_chain(self):
        self.router(1)
        self.router(2, 1)
        self.router(3, 2)
        a, b = self.client(1), self.client(3)
        seen = []
        self.kept.append(a.liveliness().declare_subscriber("g/**", lambda x: seen.append((str(x.key_expr), x.kind == zenoh.SampleKind.PUT))))
        token = b.liveliness().declare_token("g/b")
        self.assertTrue(eventually(lambda: seen == [("g/b", True)]), seen)
        self.assertEqual([str(r.ok.key_expr) for r in a.liveliness().get("g/**")], ["g/b"])
        token.undeclare()
        self.assertTrue(eventually(lambda: seen == [("g/b", True), ("g/b", False)]), seen)
        self.kept.append(b.liveliness().declare_token("g/c"))
        self.assertTrue(eventually(lambda: len(seen) == 3), seen)
        # the router in the middle goes away: what is behind it is gone
        self.end(2)
        self.assertTrue(eventually(lambda: seen[3:] == [("g/c", False)]), seen)
        self.router(2, 1)
        self.assertTrue(eventually(lambda: seen[4:] == [("g/c", True)], 12), (seen, self.log()))

    def test_a_ring_that_breaks(self):
        self.router(1)
        self.router(2, 1)
        self.router(3, 2, 1)
        self.router(4, 3, 1)
        ends = {n: self.client(n) for n in (1, 2, 3, 4)}
        got = {n: self.subscribed(ends[n], "k/*") for n in ends}
        for a in ends:
            for b in ends:
                self.reaches(ends[a], "k/x", got[b])

        def each_once(those):
            time.sleep(0.3)
            for g in got.values():
                g.clear()
            for a in those:
                for i in range(20):
                    ends[a].put("k/x", "%d.%d" % (a, i))
            wanted = sorted("%d.%d" % (a, i) for a in those for i in range(20))
            for b in those:
                self.assertTrue(eventually(lambda: len(got[b]) >= len(wanted)), (b, len(got[b]), self.log()))
            time.sleep(0.2)
            for b in those:
                self.assertEqual(sorted(got[b]), wanted, "at %d" % b)

        each_once([1, 2, 3, 4])
        self.end(1)
        for a in (2, 3, 4):
            for b in (2, 3, 4):
                self.reaches(ends[a], "k/x", got[b])
        each_once([2, 3, 4])

    def test_peers_at_routers(self):
        self.router(1)
        self.router(2, 1)
        a, b, c = self.peer(1), self.peer(1), self.client(2)
        got = {x: self.subscribed(s, "k/*") for x, s in (("a", a), ("b", b), ("c", c))}
        sessions = {"a": a, "b": b, "c": c}
        for x in sessions:
            for y in sessions:
                self.reaches(sessions[x], "k/%s" % x, got[y])
        for g in got.values():
            g.clear()
        for x in sessions:
            for i in range(10):
                sessions[x].put("k/" + x, "%s%d" % (x, i))
        wanted = sorted("%s%d" % (x, i) for x in sessions for i in range(10))
        for g in got.values():
            self.assertTrue(eventually(lambda: sorted(g) == wanted), sorted(g))
        # the peers have found each other
        self.assertEqual([str(z) for z in a.info.peers_zid()], [str(b.info.zid())])
        self.kept.append(b.declare_queryable("q", lambda q: q.reply("q", "b")))
        self.assertTrue(eventually(lambda: [r.ok.payload.to_string() for r in c.get("q", timeout=3)] == ["b"]))
        self.assertEqual([r.ok.payload.to_string() for r in a.get("q", timeout=3)], ["b"])
        self.kept.append(a.liveliness().declare_token("t/a"))
        for s in (b, c):
            self.assertTrue(eventually(lambda: [str(r.ok.key_expr) for r in s.liveliness().get("t/*")] == ["t/a"]))

    def test_a_peer_at_two_routers(self):
        self.router(1)
        self.router(2, 1)
        self.router(3, 1, 2)
        p, c = self.peer(1, 2), self.client(3)
        at_p, at_c = self.subscribed(p, "k"), self.subscribed(c, "k")
        self.reaches(c, "k", at_p)
        self.reaches(p, "k", at_c)
        time.sleep(0.5)
        at_p.clear()
        at_c.clear()
        for i in range(10):
            c.put("k", "c%d" % i)
            p.put("k", "p%d" % i)
        wanted = sorted("%s%d" % (x, i) for x in "cp" for i in range(10))
        self.assertTrue(eventually(lambda: len(at_p) >= 20 and len(at_c) >= 20), (at_p, at_c))
        time.sleep(0.3)
        self.assertEqual((sorted(at_p), sorted(at_c)), (wanted, wanted))


class LoupsPeers(unittest.TestCase):
    """Loup's programs as peers."""

    def setUp(self):
        self.kept = []

    def program(self, *args):
        p = Program(*args)
        self.addCleanup(p.stop)
        return p

    def zenoh(self, mode, listen=(), connect=(), **more):
        quoted = lambda l: "[%s]" % ",".join('"%s"' % x for x in l)
        s = zenoh.open(config(mode, listen_endpoints=quoted(listen), connect_endpoints=quoted(connect), **more))
        self.addCleanup(s.close)
        return s

    def new(self):
        return "tcp/127.0.0.1:%d" % free_port()

    LISTENS = "peer,scouting=,listen=tcp/127.0.0.1:0"

    def test_with_zenohs_peer(self):
        """Loup's programs connect to Zenoh's peer."""
        at = self.new()
        s = self.zenoh("peer", [at])
        where = self.LISTENS + ",connect=" + at
        got = []
        self.kept.append(s.declare_subscriber("demo/**", lambda x: got.append(x.payload.to_string())))
        self.kept.append(s.declare_queryable("q/**", lambda q: q.reply("q/1", "one")))
        for value in ("a", "b" * 100000):
            self.assertEqual(self.program("z_put", "demo/x", value, where).end()[0], 0)
        self.assertTrue(eventually(lambda: got == ["a", "b" * 100000]))
        code, lines = self.program("z_get", "q/*", where).end()
        self.assertEqual((code, lines[1:]), (0, [">> Received ('q/1': 'one')"]))
        p = self.program("z_sub", "back/**", where, "3")
        a = self.program("z_queryable", "asked", "me", where, "1")
        self.assertTrue(p.has("Declared") and a.has("Declared"))
        publisher = s.declare_publisher("back/x")
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        for x in ("1", "2", "3"):
            publisher.put(x)
        code, lines = p.end()
        self.assertEqual([l[-3:-1] for l in lines[1:]], ["1'", "2'", "3'"])
        self.assertTrue(eventually(lambda: [r.ok.payload.to_string() for r in s.get("asked", timeout=2)] == ["me"]))
        a.end()
        self.assertTrue(eventually(lambda: list(s.info.peers_zid()) == []))

    def test_more_than_a_peer_takes_at_once(self):
        """The program is slower than who publishes. All must come, in order, and the program must end after that."""
        at = self.new()
        p = self.program("z_sub", "k", "peer,scouting=,listen=" + at, "20000")
        self.assertTrue(p.has("Declared"))
        publisher = self.zenoh("peer", ["tcp/127.0.0.1:0"], [at]).declare_publisher("k", congestion_control=zenoh.CongestionControl.BLOCK)
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        for i in range(20000):
            publisher.put(str(i))
        code, lines = p.end()
        self.assertEqual(code, 0)
        self.assertEqual([l.split("'")[-2] for l in lines[1:]], [str(i) for i in range(20000)])

    def test_zenohs_peer_connects(self):
        at = self.new()
        p = self.program("z_sub", "k/**", "peer,scouting=,listen=" + at, "2")
        self.assertTrue(p.has("Declared"))
        s = self.zenoh("peer", ["tcp/127.0.0.1:0"], [at])
        s.put("k/1", "one")
        c = self.zenoh("client", [], [at])
        c.put("k/2", "two")
        code, lines = p.end()
        self.assertEqual((code, sorted(l[-6:-1] for l in lines[1:])), (0, ["'one'", "'two'"]))

    def test_liveliness(self):
        at = self.new()
        s = self.zenoh("peer", [at])
        seen = []
        self.kept.append(s.liveliness().declare_subscriber("g/*", lambda x: seen.append((str(x.key_expr), x.kind == zenoh.SampleKind.PUT))))
        token = s.liveliness().declare_token("g/python")
        watch = self.program("z_liveliness", "sub", "g/*", self.LISTENS + ",connect=" + at)
        self.assertTrue(watch.has(">> New alive token ('g/python')"))
        p = self.program("z_liveliness", "token", "g/loup", self.LISTENS + ",connect=" + at)
        # (the watching one has it from the other peer itself)
        self.assertTrue(watch.has(">> New alive token ('g/loup')"), watch.lines)
        self.assertTrue(eventually(lambda: ("g/loup", True) in seen))
        code, lines = self.program("z_liveliness", "get", "g/*", self.LISTENS + ",connect=" + at).end()
        self.assertEqual(sorted(lines), [">> Alive token ('g/loup')", ">> Alive token ('g/python')"])
        p.stop()
        self.assertTrue(watch.has(">> Dropped token ('g/loup')"))
        self.assertTrue(eventually(lambda: ("g/loup", False) in seen))
        token.undeclare()
        self.assertTrue(watch.has(">> Dropped token ('g/python')"))

    def test_peers_find_each_other(self):
        """Two that are connected to a third, which then goes away."""
        for loups in (True, False):
            at = self.new()
            if loups:
                middle = self.program("z_sub", "nothing", "peer,scouting=,listen=" + at)
                self.assertTrue(middle.has("Declared"))
            else:
                middle = zenoh.open(config("peer", listen_endpoints='["%s"]' % at))
            p = self.program("z_sub", "k", self.LISTENS + ",connect=" + at)
            self.assertTrue(p.has("Declared"))
            s = self.zenoh("peer", ["tcp/127.0.0.1:0"], [at])
            self.assertTrue(eventually(lambda: len(list(s.info.peers_zid())) == 2))
            s.put("k", "with")
            self.assertTrue(p.has("'with'"))
            middle.stop() if loups else middle.close()
            self.assertTrue(eventually(lambda: len(list(s.info.peers_zid())) == 1))
            s.put("k", "without")
            self.assertTrue(p.has("'without'"))
            time.sleep(0.2)
            self.assertEqual(len(p.lines), 3)

    def test_two_loup_sessions(self):
        code, lines = self.program("two_sessions", "peers").end(30)
        self.assertEqual((code, lines[-1]), (0, "ok"), lines)

    def test_both_connect_at_once(self):
        for loups in (True, True, False, False):
            a, b = self.new(), self.new()
            p = self.program("z_sub", "k", "peer,scouting=,listen=%s,connect=%s" % (a, b), "1")
            if loups:
                q = self.program("z_queryable", "k", "v", "peer,scouting=,listen=%s,connect=%s" % (b, a))
                s = self.zenoh("client", [], [b])
                self.assertTrue(q.has("Declared"))
            else:
                s = self.zenoh("peer", [b], [a])
                publisher = s.declare_publisher("k")
                self.assertTrue(eventually(lambda: publisher.matching_status.matching))
            self.assertTrue(p.has("Declared"))
            time.sleep(0.5)
            if loups:
                code, lines = self.program("z_put", "k", "one", self.LISTENS + ",connect=" + b).end()
                self.assertEqual(code, 0)
            else:
                publisher.put("one")
            code, lines = p.end()
            self.assertEqual((code, lines[1:]), (0, [">> [Subscriber] Received PUT ('k': 'one')"]))

    def test_scouting(self):
        """Nobody is told where the others are. (The port is this test's own.)"""
        group = "224.0.0.224:%d" % free_port()
        far = "tcp/0.0.0.0:0"
        p = self.program("z_sub", "k", "peer,listen=%s,scouting=%s" % (far, group), "2")
        self.assertTrue(p.has("Declared"))
        s = self.zenoh("peer", [far], [], scouting_multicast_enabled="true", scouting_multicast_address='"%s"' % group)
        publisher = s.declare_publisher("k")
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        publisher.put("one")
        self.assertEqual(self.program("z_put", "k", "two", "peer,listen=%s,scouting=%s" % (far, group)).end()[0], 0)
        code, lines = p.end()
        self.assertEqual((code, [l.split("'")[-2] for l in lines[1:]]), (0, ["one", "two"]))
        r = self.program("zenohd", "-l", "tcp/0.0.0.0:0", "--scouting", group)
        self.assertTrue(r.has("listening"))
        self.assertTrue(eventually(lambda: len(list(s.info.routers_zid())) == 1, 12))
        self.assertTrue(r.has(": peer"))

    def with_routers(self, first, second):
        at = [self.new(), self.new()]
        for i, kind in enumerate((first, second)):
            if kind == "L":
                r = self.program("zenohd", "--no-multicast-scouting", "-l", at[i], *(["-e", at[0]] if i else []))
                self.assertTrue(r.has("listening on"))
            else:
                self.zenoh("router", [at[i]], [at[0]] if i else [])
        p = self.program("z_sub", "k/**", self.LISTENS + ",connect=" + at[0], "3")
        a = self.program("z_queryable", "q", "me", self.LISTENS + ",connect=" + at[1], "1")
        w = self.program("z_liveliness", "sub", "g/*", self.LISTENS + ",connect=" + at[0])
        self.assertTrue(p.has("Declared") and a.has("Declared") and w.has("Declared"))
        c = self.zenoh("client", [], [at[1]])
        publisher = c.declare_publisher("k/1")
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        publisher.put("client")
        self.assertEqual(self.program("z_put", "k/2", "loup", self.LISTENS + ",connect=" + at[1]).end()[0], 0)
        self.assertEqual(self.program("z_put", "k/2", "loup", self.LISTENS + ",connect=" + at[0]).end()[0], 0)
        code, lines = p.end()
        self.assertEqual((code, sorted(l.split("'")[-2] for l in lines[1:])), (0, ["client", "loup", "loup"]))
        token = c.liveliness().declare_token("g/c")
        self.assertTrue(w.has("New alive token ('g/c')"))
        code, lines = self.program("z_liveliness", "get", "g/*", self.LISTENS + ",connect=" + at[0]).end()
        self.assertEqual(lines, [">> Alive token ('g/c')"])
        token.undeclare()
        self.assertTrue(w.has("Dropped token ('g/c')"))
        self.assertEqual([r.ok.payload.to_string() for r in c.get("q", timeout=3)], ["me"])

    def test_at_loups_routers(self):
        self.with_routers("L", "L")

    def test_at_zenohs_routers(self):
        self.with_routers("Z", "Z")

    def test_at_routers_of_both(self):
        self.with_routers("L", "Z")
        self.with_routers("Z", "L")


class LoupsRouters(Network, unittest.TestCase):
    kinds = "L"


class LoupBetweenZenohs(Network, unittest.TestCase):
    kinds = "ZL"


class ZenohBetweenLoups(Network, unittest.TestCase):
    kinds = "LZ"


if __name__ == "__main__":
    unittest.main(verbosity=2)
