# Where this is

## Works, and is tested

- **Codec**: 550 messages that upstream's codec wrote are read, and written again byte for byte.
- **Key expressions**: upstream's own cases.
- **Links, session rules, router tables**: unit tests without I/O, with whole networks of routers, peers and clients.
- **Ways between routers**: the same trees as upstream's (petgraph's Bellman-Ford) for the graphs in `tests/vectors/graph.txt`.
- **TLS and authentication** (`tests/interop/security.py`): Zenoh's clients, router and peers with Loup's in both directions, and openssl's
  client; four kinds of keys, chains, mutual TLS, wrong names, CAs, keys and dates, a changed record; right, wrong and missing passwords and
  RSA keys, garbage and silence; the router's memory stays level while data goes through. `tests/unit/auth_test.lpscr` without I/O.
- **Against Eclipse Zenoh 1.10.2** (`tests/interop/interop.py`): the Loup programs with Zenoh's router, and with Loup's; Python clients
  through Loup's router; garbage, stalled clients, a router that goes away and comes back.
  Chains and rings of routers, all Loup's or mixed with Zenoh's in both orders, with a router that fails; peers at routers and at
  two routers; Loup's peers with Zenoh's in both directions, both at once, by gossip and by multicast.

## Known gaps in what is there

- A client does not look for its router by multicast.
- Scouting and gossip tell IPv4 addresses only.
- A peer that is connected to several routers can have its samples delivered twice to clients of some of them. Upstream does the
  same; the unit test `routing_test` pins it.
- A peer waits up to half a second with its first message, until it knows the others. What is put while no other is known is lost,
  as with upstream.
- It runs on one processor. A client that stops reading holds up who publishes to it with `block`, for up to 4 seconds; then it
  is closed.
- Session: no `undeclareKeyexpr`, no matching status for Loup publishers, no `Querier`, no advanced publishers and subscribers.
- `TCP_NODELAY` is set by a system call for x86-64 Linux; other platforms do not build.
- IPv6 locators are parsed, but were never tried: the machine that this was tested on has no IPv6.
- Tested with Loup built from source; the unit tests ran with `loup-bootstrap test`, not yet with `loup test --strict`.
- Locators take addresses, not host names.
- Large messages are slower than upstream's by a factor of 10 to 30; with TLS they go at 8 to 13 MB/s.
- TLS: 1.3 only; no resumption, no list of public CAs, certificates are not looked at again while a connection lasts (upstream can
  close it when one expires), no revocation.
- A TLS handshake keeps about 30 kB in the router for good, measured with 300 handshakes one after another and `loup.crypto` of
  26 December 2026; with the package of two days before, 290 kB. It also takes 45 ms of the only processor, and there is no limit to handshakes.
- `loup.crypto` was not audited; its RSA and AES are not constant in time.
- Authentication with keys was tried with Zenoh's client at Loup's router, and between Loup's nodes, but not with Loup's client at Zenoh's
  router: a router of upstream's that gets its key from a configuration refuses everybody.
- Passwords and keys come from files or from the program; they cannot be changed while it runs.

## Not started

Regions and gateways as configuration, other links than TCP and TLS, shared memory, access control,
compression, storages, plugins, configuration files.
