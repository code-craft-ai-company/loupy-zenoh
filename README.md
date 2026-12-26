# loupy-zenoh

A port of [Eclipse Zenoh](https://zenoh.io) 1.10.2 to the Loup language: a library for clients and peers, and a router. They speak
Zenoh's own wire protocol (version 9) and are tested against Eclipse Zenoh's Python binding and router.

It is a first version, and **a part of Zenoh**: clients, peers and routers, over TCP and TLS. See [what is there](#what-is-there) before you
plan with it.

```loup
from zenoh.session.api import (Session, SessionConfig, openSession);

async func work(session: Session): Task[void] {
    let subscriber = session.declareSubscriber("demo/**");
    await session.put("demo/hello", b"Hello");
    match await subscriber.receive() {
        Some(sample) => { println(sample.key + ": " + sample.text()); }
        None => {}
    }
    session.close();
}

async func main(): Task[void] {
    let session = await openSession(SessionConfig(connect=["tcp/127.0.0.1:7447"]));
    await group {
        spawn session.run();
        spawn work(session);
    }
}
```

A peer needs no router. `SessionConfig(mode=PEER)` (`PEER` is in `zenoh.protocol.core`) listens, finds other peers and routers on
the local network by multicast, and connects to them; `connect=[..]` names others, and `scouting=""` turns the looking off.

## What is there

| | |
|---|---|
| Key expressions | all of canonical form, matching, inclusion; `$*`; checked against upstream's own cases |
| Session | as a client or as a peer: put, delete, publishers, subscribers, queries with values and errors, queryables, liveliness tokens, attachments, encodings, priorities, block and drop, large messages, connecting again |
| Router `zenohd` | carries all of that between clients, peers and other routers, in any topology, and finds another way when a router goes; timestamps; query targets; wildcard routes; tells publishers whether anyone listens |
| Finding others | by multicast (IPv4), and by gossip: peers tell each other of those they know |
| Links | TCP; TLS 1.3, also with certificates of clients (mutual TLS) |
| Authentication | Zenoh's own: users with passwords, and RSA keys |

**Not there**: clients that find their router by multicast (they are told its address), regions and gateways other than the default ones,
weights of links between routers in a configuration, QUIC, UDP, WebSocket and serial links, TLS 1.2, shared memory, access control (who is
let in may read and write everything), compression, storages, plugins, the REST API, configuration files, zenoh-ext, host names in locators (addresses only).

Programs run on x86-64 Linux.

## Build and try

The Loup toolchain (1.36) must be in `~/.loup/bin`, or in `$LOUP_HOME/bin`, with the package `loup.crypto` 0.1 that belongs to it in
`share/loup/packages/loup/crypto` beside that `bin`. Take it from Loup's sources of 26 December 2026 or later: with an older one, a TLS
handshake keeps ten times the memory.

```bash
tools/build.sh                  # build/zenohd, build/z_put, ...: static executables
build/zenohd -l tcp/127.0.0.1:7447    # a router for this machine; without -l: port 7447 of all addresses
build/z_sub 'demo/**'
build/z_put demo/hello 'Hello'

build/zenohd -l tcp/127.0.0.1:7448 -e tcp/127.0.0.1:7447    # a second router, connected to the first
build/z_sub 'demo/**' peer                                 # a peer, which finds others itself
build/z_put demo/hello 'Hello' peer,connect=tcp/127.0.0.1:7447
```

`examples/` has `z_put`, `z_sub`, `z_get`, `z_queryable` and `z_liveliness`.

Without `-l` the router listens on `tcp/[::]:7447`, as Zenoh's does, or on `tcp/0.0.0.0:7447` where there is no IPv6. It answers
nodes that look for routers on the local network, unless it is given `--no-multicast-scouting`.
**Without the options of the next section, whoever can reach the port of a router, or of a peer, can read and write everything.** A
peer listens on a free port of all addresses if `listen` does not say otherwise.

## TLS and authentication

```bash
build/zenohd -l tls/0.0.0.0:7447 --tls-cert router.pem --tls-key router.key --passwords users.txt    # lines like ann:her-password
build/z_put demo/hello 'Hello' tls/192.0.2.1:7447,tls-ca=ca.pem,user=ann,password-file=ann.txt

build/zenohd -l tls/0.0.0.0:7447 --tls-cert router.pem --tls-key router.key --tls-ca ca.pem --tls-mutual    # with certificates
build/z_put demo/hello 'Hello' tls/192.0.2.1:7447,tls-ca=ca.pem,tls-cert=me.pem,tls-key=me.key
```

`build/zenohd --help` lists all options. In a program, `SessionConfig(tls=TlsConfig(..), auth=AuthConfig(..))` takes the same things as
text (`zenoh.tls.config`, `zenoh.transport.auth`). All files are PEM; certificates and their keys can be RSA, P-256, P-384 or Ed25519. The
name in a certificate has to be the address in the locator, or `localhost` for 127.0.0.1. There is no list of public CAs in here:
`tls-ca` has to be given.

Know this before you rely on it:

- **Nobody has audited it.** The TLS is this port's own, with the cryptography of Loup's package `loup.crypto`, which is not made
  to resist somebody who measures how long it takes.
- A node lets in, and connects to, only those that take part in the same authentication, as with upstream. One with a `user` but no
  `passwords` lets nobody in.
- Passwords without TLS: they are not sent, but who listens to a connection can try passwords against it at leisure, and what is
  sent after it is neither secret nor protected.
- A handshake takes the router about 45 ms, in which it does nothing else, and keeps about 30 kB of memory for good. There is no
  limit to how many somebody can start: do not open such a port to the Internet.

## Test

```bash
tools/test.sh                                   # the parts without I/O, in the interpreter
pip install eclipse-zenoh==1.10.2
python3 tests/interop/interop.py                # against Eclipse Zenoh, after tools/build.sh
python3 tests/interop/security.py               # TLS and authentication; needs openssl
```

## How fast

Measured once, on one machine with 4 processors, from a Python publisher through the router to a Python subscriber: about 90,000
messages of 8 bytes a second (Eclipse Zenoh's router: 170,000 to 200,000), and about 100 MB/s with messages of 10 kB or 1 MB
(Eclipse Zenoh's: 1,000 to 3,000 MB/s).

With TLS on both sides: 40,000 to 90,000 messages of 8 bytes a second, and 8 to 13 MB/s with messages of 10 kB or 1 MB, with
ChaCha20-Poly1305, which this port asks for first. AES-GCM, which it takes only when the other side has nothing else, is about 60
times slower.

## License

EPL-2.0 or Apache-2.0, as Eclipse Zenoh; see [NOTICE.md](NOTICE.md). This is not a project of the Eclipse Foundation.
