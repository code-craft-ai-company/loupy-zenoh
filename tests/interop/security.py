#!/usr/bin/env python3
"""TLS and authentication, with Eclipse Zenoh 1.10.2 at the other side, and with openssl: as interop.py. The keys and certificates are
made by pki.py, for each run."""
import json
import pathlib
import socket
import subprocess
import tempfile
import time
import unittest

import zenoh

from interop import Program, eventually, free_port
import pki

PKI = tempfile.TemporaryDirectory(prefix="zenoh-pki-")
D = pathlib.Path(PKI.name)
KEYS = ("rsa", "p256", "p384", "ed25519")


def setUpModule():
    pki.make(str(D))
    (D / "users").write_text("ann:secret of ann\n\n  bob : 1234 \n")
    (D / "good").write_text("secret of ann\n")
    (D / "bad").write_text("secret of bob\n")


def tearDownModule():
    PKI.cleanup()


def path(name):
    return str(D / name)


def open_zenoh(mode, values):
    c = zenoh.Config()
    c.insert_json5("mode", json.dumps(mode))
    c.insert_json5("scouting/multicast/enabled", "false")
    for key, value in values.items():
        c.insert_json5(key, json.dumps(value))
    return zenoh.open(c)


def tls(ca="ca.pem", listen=None, connect=None, mutual=None, any_name=False):
    """Zenoh's configuration of TLS."""
    v = {"transport/link/tls/root_ca_certificate": path(ca)}
    if listen:
        v["transport/link/tls/listen_certificate"] = path(listen + ".pem")
        v["transport/link/tls/listen_private_key"] = path(listen + ".key")
    if connect:
        v["transport/link/tls/connect_certificate"] = path(connect + ".pem")
        v["transport/link/tls/connect_private_key"] = path(connect + ".key")
    if mutual or connect:
        v["transport/link/tls/enable_mtls"] = True
    if any_name:
        v["transport/link/tls/verify_name_on_connect"] = False
    return v


def loup_tls(ca="ca.pem", own=None, mutual=False, any_name=False, key=None, connect=None):
    """The same as options of Loup's programs."""
    o = [("tls-ca", path(ca))]
    if own:
        o += [("tls-cert", path(own + ".pem")), ("tls-key", path(key or own + ".key"))]
    if connect:
        o += [("tls-connect-cert", path(connect + ".pem")), ("tls-connect-key", path(connect + ".key"))]
    if mutual:
        o.append(("tls-mutual", None))
    if any_name:
        o.append(("tls-any-name", None))
    return o


def flags(options):
    out = []
    for name, value in options:
        out += ["--" + name] + ([] if value is None else [value])
    return out


def commas(options):
    return "".join("," + name + ("" if value is None else "=" + value) for name, value in options)


class Base(unittest.TestCase):
    protocol = "tls"

    def setUp(self):
        self.port = free_port()
        self.locator = "%s/127.0.0.1:%d" % (self.protocol, self.port)

    def program(self, *args):
        p = Program(*args)
        self.addCleanup(p.stop)
        return p

    def loups_router(self, options, *more, locator=None):
        r = self.program("zenohd", "--no-multicast-scouting", "-l", locator or self.locator, *flags(options), *more)
        self.assertTrue(r.has("listening on"), r.lines)
        return r

    def zenohs_router(self, values, locator=None, connect=()):
        r = open_zenoh("router", {"listen/endpoints": [locator or self.locator], "connect/endpoints": list(connect), **values})
        self.addCleanup(r.close)
        return r

    def client(self, values, locator=None, timeout=5000):
        s = open_zenoh("client", {"connect/endpoints": [locator or self.locator], "connect/timeout_ms": timeout, **values})
        self.addCleanup(s.close)
        return s

    def refused(self, values, locator=None):
        with self.assertRaises(zenoh.ZError):
            self.client(values, locator, 1000)

    def passes(self, a, b, size=300000):
        """What `a` puts, `b` gets."""
        got = []
        keep = b.declare_subscriber("x/**", lambda s: got.append(s.payload.to_bytes()))
        publisher = a.declare_publisher("x/y", congestion_control=zenoh.CongestionControl.BLOCK)
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        sent = [b"", b"one", bytes(range(256)) * (size // 256)]
        for data in sent:
            publisher.put(data)
        self.assertTrue(eventually(lambda: len(got) == 3))
        self.assertEqual(got, sent)
        keep.undeclare()

    def loup_puts(self, at, session, value="v"):
        """Loup's z_put, as a client of `at`, reaches `session`."""
        got = []
        keep = session.declare_subscriber("p/**", lambda s: got.append(s.payload.to_string()))
        time.sleep(0.2)
        code, lines = self.program("z_put", "p/q", value, at).end()
        self.assertEqual(code, 0, lines)
        self.assertTrue(eventually(lambda: got == [value]), got)
        keep.undeclare()

    def loup_is_refused(self, at, why):
        code, lines = self.program("z_put", "p/q", "v", at).end()
        self.assertNotEqual(code, 0)
        self.assertIn(why, "\n".join(lines))


class Tls(Base):
    def test_zenohs_clients_at_loups_router(self):
        for kind in KEYS:
            with self.subTest(kind):
                locator = "tls/127.0.0.1:%d" % free_port()
                r = self.loups_router(loup_tls(own="server-" + kind), locator=locator)
                self.passes(self.client(tls(), locator), self.client(tls(), locator))
                r.stop()

    def test_loups_clients_at_zenohs_router(self):
        for kind in KEYS:
            with self.subTest(kind):
                locator = "tls/127.0.0.1:%d" % free_port()
                r = self.zenohs_router(tls(listen="server-" + kind), locator)
                self.loup_puts(locator + commas(loup_tls()), r, "w" * 100000)

    def test_older_forms_of_keys(self):
        for own, key in (("server-p256", "server-p256.sec1"), ("server-rsa", "server-rsa.pkcs1")):
            with self.subTest(key):
                locator = "tls/127.0.0.1:%d" % free_port()
                self.loups_router(loup_tls(own=own, key=key), locator=locator)
                self.client(tls(), locator)

    def test_names(self):
        self.loups_router(loup_tls(own="server-p256"))
        self.client(tls(), "tls/localhost:%d" % self.port)
        self.assertEqual(self.program("z_put", "p", "v", "tls/localhost:%d" % self.port + commas(loup_tls())).end()[0], 0)

    def test_a_certificate_for_another_name(self):
        r = self.loups_router(loup_tls(own="elsewhere"))
        self.refused(tls())
        self.client(tls(any_name=True))
        self.loup_is_refused(self.locator + commas(loup_tls()), "name_mismatch")
        self.assertEqual(self.program("z_put", "p", "v", self.locator + commas(loup_tls(any_name=True))).end()[0], 0)
        other = "tls/127.0.0.1:%d" % free_port()
        self.zenohs_router(tls(listen="elsewhere"), other)
        self.loup_is_refused(other + commas(loup_tls()), "name_mismatch")

    def test_a_ca_that_is_not_trusted(self):
        r = self.loups_router(loup_tls(own="server-p256"))
        self.refused(tls(ca="other-ca.pem"))
        self.refused(tls(ca="other-ca.pem", any_name=True))
        self.assertTrue(r.has("the other side sent the alert"))
        for any_name in (False, True):
            self.loup_is_refused(self.locator + commas(loup_tls(ca="other-ca.pem", any_name=any_name)), "unknown_issuer")

    def test_a_chain(self):
        chain = [("tls-ca", path("ca.pem")), ("tls-cert", path("below-chain.pem")), ("tls-key", path("below.key"))]
        self.loups_router(chain)
        self.client(tls())
        self.assertEqual(self.program("z_put", "p", "v", self.locator + commas(loup_tls())).end()[0], 0)

    def test_loups_router_asks_for_certificates(self):
        r = self.loups_router(loup_tls(own="server-p256", mutual=True))
        self.refused(tls())
        self.assertTrue(r.has("the client has no certificate"))
        self.refused(tls(connect="stranger"))
        self.assertTrue(r.has("unknown_issuer"))
        self.refused(tls(connect="only-server"))
        self.assertTrue(r.has("wrong_key_usage"))
        self.passes(self.client(tls(connect="client")), self.client(tls(connect="client-rsa")))
        self.loup_is_refused(self.locator + commas(loup_tls()), "certificate_required")
        self.loup_is_refused(self.locator + commas(loup_tls(own="stranger")), "bad_certificate")
        self.assertEqual(self.program("z_put", "p", "v", self.locator + commas(loup_tls(own="client"))).end()[0], 0)

    def test_zenohs_router_asks_for_certificates(self):
        r = self.zenohs_router(tls(listen="server-p256", mutual=True))
        self.loup_puts(self.locator + commas(loup_tls(own="client")), r)
        self.loup_puts(self.locator + commas(loup_tls(own="client-rsa")), r)
        self.loup_is_refused(self.locator + commas(loup_tls()), "TLS: ")
        self.loup_is_refused(self.locator + commas(loup_tls(own="stranger")), "TLS: ")

    def test_routers(self):
        """A chain: Zenoh's, Loup's, Loup's, Zenoh's; each asks the one before it for its certificate."""
        a, b, c, d = ("tls/127.0.0.1:%d" % free_port() for _ in range(4))
        first = self.zenohs_router(tls(listen="server-rsa", connect="client", mutual=True), a)
        self.loups_router(loup_tls(own="server-p256", mutual=True), "-e", a, locator=b)
        self.loups_router(loup_tls(own="server-p384", mutual=True, connect="client"), "-e", b, locator=c)
        last = self.zenohs_router(tls(listen="server-p256", connect="client-rsa", mutual=True), d, [c])
        self.passes(first, last)
        self.passes(last, first)

    def test_peers(self):
        options = commas(loup_tls(own="server-p256", mutual=True))
        sub = self.program("z_sub", "x/**", "peer,scouting=,listen=" + self.locator + options, "2")
        self.assertTrue(sub.has("Declared"))
        self.assertEqual(self.program("z_put", "x/loup", "v", "peer,scouting=,listen=tls/127.0.0.1:0,connect=" + self.locator + options).end()[0], 0)
        s = open_zenoh("peer", {"connect/endpoints": [self.locator], "listen/endpoints": [], **tls(connect="client")})
        self.addCleanup(s.close)
        publisher = s.declare_publisher("x/zenoh")
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        publisher.put("w")
        code, lines = sub.end()
        self.assertEqual(code, 0)
        self.assertIn("'x/loup': 'v'", lines[-2])
        self.assertIn("'x/zenoh': 'w'", lines[-1])

    def test_tcp_and_tls_at_one_router(self):
        plain = "tcp/127.0.0.1:%d" % free_port()
        self.loups_router(loup_tls(own="server-p256"), "-l", plain)
        self.passes(self.client({}, plain), self.client(tls()))
        self.refused({}, "tcp/127.0.0.1:%d" % self.port)

    def test_much(self):
        r = self.loups_router(loup_tls(own="server-p256"))

        def memory():
            with open("/proc/%d/status" % r.process.pid) as f:
                return [int(line.split()[1]) for line in f if line.startswith("VmRSS")][0]

        sent = 20000
        a, b = self.client(tls()), self.client(tls())
        got = []
        keep = b.declare_subscriber("m", lambda s: got.append(len(s.payload)))
        publisher = a.declare_publisher("m", congestion_control=zenoh.CongestionControl.BLOCK)
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        for i in range(20000):
            publisher.put(str(i))
        sizes = []
        for n in (20010, 20030):
            for i in range(n - sent):
                publisher.put(b"z" * 1000000)
            sent = n
            self.assertTrue(eventually(lambda: len(got) == n, 30), len(got))
            sizes.append(memory())
        # (what went through is forgotten: 20 MB came in, and went out, in between)
        self.assertLess(sizes[1] - sizes[0], 8000)

    def test_the_router_comes_back(self):
        r = self.loups_router(loup_tls(own="server-p256"))
        p = self.program("z_sub", "x/**", self.locator + commas(loup_tls()), "1")
        self.assertTrue(p.has("Declared"))
        r.stop()
        self.loups_router(loup_tls(own="server-p256"))
        publisher = self.client(tls()).declare_publisher("x/a")
        self.assertTrue(eventually(lambda: publisher.matching_status.matching))
        publisher.put("after")
        code, lines = p.end()
        self.assertEqual(code, 0)
        self.assertIn("after", lines[-1])

    def openssl(self, *args, say=b""):
        p = subprocess.run(["openssl", "s_client", "-connect", "127.0.0.1:%d" % self.port, "-CAfile", path("ca.pem"), *args],
                           input=say, capture_output=True, timeout=20)
        return (p.stdout + p.stderr).decode("latin1")

    def test_both_ends_in_one_program(self):
        code, lines = self.program("tls_ends", str(D) + "/").end(40)
        self.assertEqual(code, 0, lines)
        got = dict(line.split(": ", 1) for line in lines)
        good = "world / hello again ended true"
        for name in KEYS + ("sec1, ip", "pkcs1", "no name check", "chain", "mtls client", "mtls client-rsa", "mtls chain", "mtls chain, no name"):
            self.assertEqual(got.pop(name), good, name)
        for name, why in {
                "wrong ca": "unknown_issuer", "wrong name": "name_mismatch", "no name check, wrong ca": "unknown_issuer",
                "wrong key": "bad_certificate_verify", "chain without its middle": "unknown_issuer", "expired": "certificate_expired",
                "mtls none": "no_certificate", "mtls only-server": "wrong_key_usage", "mtls stranger": "unknown_issuer",
                "server cert for clients": "wrong_key_usage", "the same, no name": "wrong_key_usage",
                "a changed record": "bad_record_mac"}.items():
            line = got.pop(name)
            self.assertIn("[" + why, line)
            self.assertNotIn("ended", line)
        self.assertEqual(got, {})

    def test_openssl(self):
        r = self.loups_router(loup_tls(own="server-p256"))
        out = self.openssl("-verify_return_error")
        self.assertIn("Verify return code: 0", out)
        self.assertIn("TLS_CHACHA20_POLY1305_SHA256", out)
        # a group that needs a second hello, and the other ciphers
        self.assertIn("Verify return code: 0", self.openssl("-groups", "P-384:P-256"))
        for cipher in ("TLS_AES_128_GCM_SHA256", "TLS_AES_256_GCM_SHA384"):
            self.assertIn("Cipher is " + cipher, self.openssl("-ciphersuites", cipher))
        # what it does not have
        self.assertIn("alert", self.openssl("-tls1_2"))
        self.assertTrue(r.has("the client has no TLS 1.3"))
        self.assertIn("alert", self.openssl("-groups", "P-384"))
        self.client(tls())

    def test_garbage_and_silence(self):
        r = self.loups_router(loup_tls(own="server-p256"))
        keep = []
        hello = b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03"
        for data in (b"GET / HTTP/1.1\r\n\r\n", b"\x16\x03\x01\xff\xff", b"\x16\x03\x01\x00\x00", hello + b"\x00" * 509, hello,
                     b"\x17\x03\x03\x00\x20" + b"a" * 32, b"\x15\x03\x01\x00\x02\x02\x28", b"\x14\x03\x03\x00\x01\x01" * 1000, b"",
                     bytes(range(256)) * 300):
            k = socket.create_connection(("127.0.0.1", self.port))
            keep.append(k)
            try:
                k.sendall(data)
            except OSError:
                pass
        self.passes(self.client(tls()), self.client(tls()))
        # one that says nothing is closed in time
        keep[8].settimeout(15)
        self.assertEqual(keep[8].recv(10), b"")
        self.assertIsNone(r.process.poll())
        for k in keep:
            k.close()

    def test_what_cannot_work_is_said(self):
        code, lines = self.program("zenohd", "--no-multicast-scouting", "-l", self.locator).end()
        self.assertEqual(code, 1)
        self.assertIn("needs the configuration of TLS", lines[-1])
        code, lines = self.program("zenohd", "--no-multicast-scouting", "-l", self.locator, "--tls-ca", path("ca.pem")).end()
        self.assertIn("a certificate and its key are needed", lines[-1])
        code, lines = self.program("zenohd", "--no-multicast-scouting", "-l", self.locator, *flags(loup_tls(own="nothing"))).end()
        self.assertIn("cannot read", lines[-1])
        self.loup_is_refused(self.locator, "needs the configuration of TLS")


def password(user, word):
    return {"transport/auth/usrpwd/user": user, "transport/auth/usrpwd/password": word}


class Auth(Base):
    protocol = "tcp"

    def test_passwords_at_loups_router(self):
        r = self.loups_router([("passwords", path("users"))])
        self.passes(self.client(password("ann", "secret of ann")), self.client(password("bob", "1234")))
        self.refused({})
        self.assertTrue(r.has("the other side has no password"))
        for user, word in (("ann", "1234"), ("ann", "secret of ann "), ("eve", "1234"), ("eve", "-")):
            self.refused(password(user, word))
        self.assertTrue(r.has("no such user, or not the user's password"))
        self.assertFalse(any("secret of" in line or "1234" in line for line in r.lines))
        self.assertEqual(self.program("z_put", "p", "v", self.locator + ",user=ann,password-file=" + path("good")).end()[0], 0)
        self.loup_is_refused(self.locator + ",user=ann,password-file=" + path("bad"), "closed by the other side")
        self.loup_is_refused(self.locator, "closed by the other side")

    def test_passwords_at_zenohs_router(self):
        r = self.zenohs_router({"transport/auth/usrpwd/dictionary_file": path("users")})
        self.loup_puts(self.locator + ",user=ann,password-file=" + path("good"), r)
        self.loup_is_refused(self.locator + ",user=ann,password-file=" + path("bad"), "closed by the other side")
        self.loup_is_refused(self.locator + ",user=eve,password-file=" + path("good"), "closed by the other side")
        self.loup_is_refused(self.locator, "closed by the other side")

    def test_a_router_that_does_not_ask(self):
        """Who has a password does not talk to one that does not ask for it, as with Zenoh."""
        self.loups_router([])
        self.refused(password("ann", "secret of ann"))
        self.loup_is_refused(self.locator + ",user=ann,password-file=" + path("good"), "does not ask for a password")

    def test_passwords_between_routers(self):
        both = [("passwords", path("users")), ("user", "ann"), ("password-file", path("good"))]
        zenohs = {"transport/auth/usrpwd/dictionary_file": path("users"), **password("bob", "1234")}
        a, b, c, d = ("tcp/127.0.0.1:%d" % free_port() for _ in range(4))
        first = self.zenohs_router(zenohs, a)
        self.loups_router(both, "-e", a, locator=b)
        self.loups_router(both, "-e", b, locator=c)
        last = self.zenohs_router(zenohs, d, [c])
        self.passes(first, last)
        self.passes(last, first)

    def test_passwords_between_peers(self):
        both = ",passwords=%s,user=ann,password-file=%s" % (path("users"), path("good"))
        sub = self.program("z_sub", "x/**", "peer,scouting=,listen=" + self.locator + both, "1")
        self.assertTrue(sub.has("Declared"))
        self.program("z_put", "x/no", "v", "peer,scouting=,listen=tcp/127.0.0.1:0,connect=" + self.locator).end()
        self.program("z_put", "x/yes", "v", "peer,scouting=,listen=tcp/127.0.0.1:0,connect=" + self.locator + both).end()
        code, lines = sub.end()
        self.assertIn("'x/yes'", lines[-1])
        self.assertEqual(len(lines), 2, lines)

    def keys(self, name):
        return {"transport/auth/pubkey/public_key_file": path(name + ".pub"), "transport/auth/pubkey/private_key_file": path(name + ".key")}

    def test_keys(self):
        r = self.loups_router([("private-key", path("bob.key")), ("known-keys", path("alice.pub"))])
        self.passes(self.client(self.keys("alice")), self.client(self.keys("alice")))
        self.refused(self.keys("mallory"))
        self.assertTrue(r.has("the other side's key is not known"))
        self.refused({})
        self.assertTrue(r.has("the other side has no key"))
        at = self.locator + ",private-key="
        self.assertEqual(self.program("z_put", "p", "v", at + path("alice.key")).end()[0], 0)
        self.assertEqual(self.program("z_put", "p", "v", at + path("alice.key") + ",known-keys=" + path("bob.pub")).end()[0], 0)
        self.loup_is_refused(at + path("alice.key") + ",known-keys=" + path("mallory.pub"), "key is not known")
        self.loup_is_refused(at + path("mallory.key"), "closed by the other side")

    def test_all_at_once(self):
        """TLS with certificates of both, a password, and keys."""
        options = loup_tls(own="server-p256", mutual=True) + [("passwords", path("users")), ("private-key", path("bob.key")), ("known-keys", path("alice.pub"))]
        locator = "tls/127.0.0.1:%d" % self.port
        self.loups_router(options, locator=locator)
        full = {**tls(connect="client"), **password("ann", "secret of ann"), **self.keys("alice")}
        self.passes(self.client(full, locator), self.client(full, locator))
        self.refused({**full, **password("ann", "no")}, locator)
        self.refused({**full, **self.keys("mallory")}, locator)

    def test_files_that_are_wrong(self):
        (D / "odd").write_text("no colon here\n")
        for options, why in (([("passwords", path("odd"))], "not user:password"), ([("user", "ann")], "a user needs a password"),
                             ([("private-key", path("server-p256.key"))], "RSA PRIVATE KEY"), ([("known-keys", path("alice.pub"))], "of no use")):
            code, lines = self.program("zenohd", "--no-multicast-scouting", "-l", self.locator, *flags(options)).end()
            self.assertEqual(code, 1)
            self.assertIn(why, lines[-1])


if __name__ == "__main__":
    unittest.main()
