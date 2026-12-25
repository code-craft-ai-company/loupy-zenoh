# loupy-zenoh

A port of [Eclipse Zenoh](https://zenoh.io) 1.10.2 to the Loup language: a client library, and a router for clients. Both speak
Zenoh's own wire protocol (version 9) and are tested against Eclipse Zenoh's Python binding and router.

It is a first version, and **a part of Zenoh**: clients and one router, over TCP. See [what is there](#what-is-there) before you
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

## What is there

| | |
|---|---|
| Key expressions | all of canonical form, matching, inclusion; `$*`; checked against upstream's own cases |
| Session (client) | put, delete, publishers, subscribers, queries with values and errors, queryables, liveliness tokens, attachments, encodings, priorities, block and drop, large messages, connecting again |
| Router `zenohd` | carries all of that between clients; timestamps; query targets; wildcard routes; tells publishers whether anyone listens |
| Links | TCP |

**Not there**: routers or peers connected to a router (`zenohd` refuses them), peer to peer sessions, finding routers by multicast
(only the messages' encoding is there), TLS, QUIC, UDP, WebSocket and serial links, shared memory, authentication and access
control, compression, storages, plugins, the REST API, configuration files, zenoh-ext, host names in locators (addresses only).

Programs run on x86-64 Linux. Python and other clients must connect in *client* mode; the default of `zenoh.open` is *peer*.

## Build and try

The Loup toolchain (1.36) must be in `~/.loup/bin`, or in `$LOUP_HOME/bin`.

```bash
tools/build.sh                  # build/zenohd, build/z_put, ...: static executables
build/zenohd -l tcp/127.0.0.1:7447    # a router for this machine; without -l: port 7447 of all addresses
build/z_sub 'demo/**'
build/z_put demo/hello 'Hello'
```

`examples/` has `z_put`, `z_sub`, `z_get`, `z_queryable` and `z_liveliness`.

Without `-l` the router listens on `tcp/[::]:7447`, as Zenoh's does; where there is no IPv6 say `-l tcp/0.0.0.0:7447`.
`zenohd` has no authentication: whoever can reach its port can read and write everything.

## Test

```bash
tools/test.sh                                   # the parts without I/O, in the interpreter
pip install eclipse-zenoh==1.10.2
python3 tests/interop/interop.py                # against Eclipse Zenoh, after tools/build.sh
```

## How fast

Measured once, on one machine with 4 processors, from a Python publisher through the router to a Python subscriber: about 90,000
messages of 8 bytes a second (Eclipse Zenoh's router: 170,000 to 200,000), and about 100 MB/s with messages of 10 kB or 1 MB
(Eclipse Zenoh's: 1,000 to 3,000 MB/s).

## License

EPL-2.0 or Apache-2.0, as Eclipse Zenoh; see [NOTICE.md](NOTICE.md). This is not a project of the Eclipse Foundation.
