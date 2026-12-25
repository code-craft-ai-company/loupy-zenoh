// Vectors for source/zenoh/router/graph.loup. The hash is computed as in zenoh/src/net/protocol/network.rs, the trees with the
// library that upstream uses.
//   H <id> <id> <low 32 bits of the hash>
//   T <number of nodes> <a-b-hash,...> <for each root, the node before each node, or -: 0.1.-,...>
use petgraph::{graph::NodeIndex, stable_graph::StableUnGraph};
use rand::Rng;
use std::{collections::hash_map::DefaultHasher, hash::Hasher};
use zenoh_protocol::core::ZenohIdProto;

fn hash(a: ZenohIdProto, b: ZenohIdProto) -> u32 {
    let mut h = DefaultHasher::default();
    let (x, y) = if a > b { (b, a) } else { (a, b) };
    h.write(&x.to_le_bytes());
    h.write(&y.to_le_bytes());
    h.finish() as u32
}
fn id() -> ZenohIdProto {
    let mut r = rand::thread_rng();
    let n = r.gen_range(1..=16);
    let mut b: Vec<u8> = (0..n).map(|_| r.gen_range(0..=255)).collect();
    b[n - 1] |= 16;
    ZenohIdProto::try_from(&b[..]).unwrap()
}
fn main() {
    let mut r = rand::thread_rng();
    for _ in 0..60 {
        let (a, b) = (id(), id());
        println!("H {} {} {}", a, b, hash(a, b));
    }
    for _ in 0..40 {
        let n = r.gen_range(2..12);
        let ids: Vec<_> = (0..n).map(|_| id()).collect();
        let mut g: StableUnGraph<(), f64> = Default::default();
        for _ in 0..n {
            g.add_node(());
        }
        let mut edges = vec![];
        for a in 0..n {
            for b in a + 1..n {
                if r.gen_bool(0.35) {
                    let h = hash(ids[a], ids[b]);
                    let w = 100f64 * (1.0 + 0.01 * ((h as f64) / u32::MAX as f64));
                    g.update_edge(NodeIndex::new(a), NodeIndex::new(b), w);
                    edges.push(format!("{}-{}-{}", a, b, h));
                }
            }
        }
        if edges.is_empty() {
            continue;
        }
        let trees: Vec<String> = (0..n)
            .map(|root| {
                let p = petgraph::algo::bellman_ford(&g, NodeIndex::new(root)).unwrap();
                let l: Vec<String> = p.predecessors.iter().map(|x| x.map_or("-".into(), |i| i.index().to_string())).collect();
                l.join(".")
            })
            .collect();
        println!("T {} {} {}", n, edges.join(","), trees.join(","));
    }
}
