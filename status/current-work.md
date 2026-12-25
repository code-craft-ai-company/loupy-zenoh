# Where this is

## Works, and is tested

- **Codec**: 550 messages that upstream's codec wrote are read, and written again byte for byte.
- **Key expressions**: upstream's own cases.
- **Links, session rules, router tables**: unit tests without I/O.
- **Against Eclipse Zenoh 1.10.2** (`tests/interop`): the Loup programs with Zenoh's router, and with Loup's; Python clients
  through Loup's router; garbage, stalled clients, a router that goes away and comes back.

## Known gaps in what is there

- `zenohd` lets in clients only. Other routers and peers are refused with a message in its log.
- It runs on one processor. A client that stops reading holds up who publishes to it with `block`, for up to 4 seconds; then it
  is closed.
- Session: no `undeclareKeyexpr`, no matching status for Loup publishers, no `Querier`, no advanced publishers and subscribers.
- `TCP_NODELAY` is set by a system call for x86-64 Linux; other platforms do not build.
- IPv6 locators are parsed, but were never tried: the machine that this was tested on has no IPv6.
- Tested with Loup built from source; the unit tests ran with `loup-bootstrap test`, not yet with `loup test --strict`.
- Locators take addresses, not host names.
- Large messages are slower than upstream's by a factor of 10 to 30.

## Not started

Routers among routers, peers, scouting by multicast, other links than TCP, shared memory, authentication, access control,
compression, storages, plugins, configuration files.
