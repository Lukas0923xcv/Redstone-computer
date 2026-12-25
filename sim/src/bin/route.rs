//! Negotiated-congestion router for console/wiring.py, which describes the geometry.
//!
//! stdin:   x-nodes z-nodes layers rounds
//!          cut K, then K lines "node node": upper-layer edges blocked by the staircase of a
//!          port, for dust and for staircases below it
//!          walls W, then one line with W nodes that no wire may use
//!          nets N, then N lines "weight hub pin pin ..."
//! stdout:  one line per net, "node parent node parent ..." from the hub outwards,
//!          or "shared K net net ..." and a line with these K nodes if some are still contested.
//! A node is layer * (x-nodes * z-nodes) + z * x-nodes + x, layer 0 lowest.
use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashSet};
use std::io::Read;

#[derive(PartialEq)]
struct Item(f64, usize);
impl Eq for Item {}
impl Ord for Item {
    fn cmp(&self, o: &Self) -> Ordering {
        o.0.total_cmp(&self.0).then(o.1.cmp(&self.1))
    }
}
impl PartialOrd for Item {
    fn partial_cmp(&self, o: &Self) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}

const NONE: usize = usize::MAX;
const WALL: usize = usize::MAX - 1;
const AGAINST: f64 = 1.6; // price factor for running across a layer's main direction

struct Board {
    nx: usize,
    nz: usize,
    layers: usize,
    cut: HashSet<(usize, usize)>,
    pin: Vec<usize>,
    exits: Vec<Vec<usize>>, // nets whose port leaves through this node
    users: Vec<Vec<usize>>, // nets with dust there
    voids: Vec<Vec<usize>>, // nets that need it empty; they may share it
    history: Vec<f64>,
}

struct Net {
    weight: f64,
    hub: usize,
    ends: Vec<usize>,
    tree: Vec<(usize, usize)>,
    voids: Vec<usize>,
}

impl Board {
    /// (next node, node that must stay empty, price factor)
    fn steps(&self, n: usize, out: &mut Vec<(usize, usize, f64)>) {
        out.clear();
        let plane = self.nx * self.nz;
        let (l, x, z) = (n / plane, n % plane % self.nx, n % plane / self.nx);
        for (dx, dz) in [(1i32, 0i32), (-1, 0), (0, 1), (0, -1)] {
            let (x2, z2) = (x as i32 + dx, z as i32 + dz);
            if x2 < 0 || z2 < 0 || x2 >= self.nx as i32 || z2 >= self.nz as i32 {
                continue;
            }
            let flat = l * plane + z2 as usize * self.nx + x2 as usize;
            if !self.cut.contains(&(n, flat)) {
                let main = ((self.layers - l) % 2 == 0) == (dx != 0); // ports leave along z
                out.push((flat, NONE, if main { 1.0 } else { AGAINST }));
                if l > 0 {
                    out.push((flat - plane, flat, 1.0));
                }
            }
            if l + 1 < self.layers && !self.cut.contains(&(n + plane, flat + plane)) {
                out.push((flat + plane, n + plane, 1.0));
            }
        }
    }

    fn others(&self, n: usize, net: usize, dust: bool) -> usize {
        let count = |v: &Vec<usize>| v.iter().filter(|&&u| u != net).count();
        count(&self.users[n]) + if dust { count(&self.voids[n]) } else { 0 }
    }

    fn price(&self, n: usize, net: usize, dust: bool, pressure: f64) -> Option<f64> {
        if self.pin[n] != NONE && self.pin[n] != net {
            return None;
        }
        let others = self.others(n, net, dust) as f64;
        let detour = if self.exits[n].iter().any(|&u| u != net) { 4.0 } else { 1.0 };
        Some((detour + self.history[n]) * (1.0 + others * pressure))
    }

    fn grow(&self, id: usize, net: &Net, pressure: f64) -> Option<(Vec<(usize, usize)>, Vec<usize>)> {
        let total = self.pin.len();
        let (mut tree, mut voids) = (vec![(net.hub, NONE)], vec![]);
        let mut state = vec![0u8; total]; // 1: in the tree, 2: kept empty
        let mut depth = vec![0f64; total];
        state[net.hub] = 1;
        let mut todo: HashSet<usize> = net.ends.iter().copied().collect();
        let keep = 0.15 + net.weight;
        let mut steps = vec![];
        while !todo.is_empty() {
            let mut best = vec![f64::INFINITY; total];
            let mut back = vec![(NONE, NONE); total];
            let mut heap = BinaryHeap::new();
            for &(n, _) in &tree {
                best[n] = keep * depth[n];
                heap.push(Item(best[n], n));
            }
            let mut found = NONE;
            while let Some(Item(cost, node)) = heap.pop() {
                if cost > best[node] {
                    continue;
                }
                if todo.contains(&node) {
                    found = node;
                    break;
                }
                self.steps(node, &mut steps);
                for &(next, void, factor) in &steps {
                    if state[next] != 0 {
                        continue;
                    }
                    // The block that carries a staircase sits where the lower layer would run
                    // straight on between the same two columns.
                    let plane = self.nx * self.nz;
                    let twin = if void == NONE {
                        next + plane
                    } else if next > node {
                        next - plane
                    } else {
                        NONE
                    };
                    // A second staircase right under or over it would lose its headroom.
                    let hairpin = match (void == NONE, next > node) {
                        (true, _) => NONE,
                        (_, true) => next.wrapping_sub(2 * plane),
                        (_, false) => next + 2 * plane,
                    };
                    if [twin, hairpin]
                        .iter()
                        .any(|&t| t < total && (state[t] == 1 || back[node].0 == t))
                    {
                        continue;
                    }
                    let Some(mut p) = self.price(next, id, true, pressure) else { continue };
                    p *= factor;
                    if void != NONE {
                        if state[void] == 1
                            || self.pin[void] < WALL
                            || self.exits[void].contains(&id) {
                            continue;
                        }
                        p += self.price(void, id, false, pressure).unwrap_or(0.0); // walls are empty anyway
                    }
                    if cost + p >= best[next] {
                        continue;
                    }
                    // The path must not enter cells it keeps empty itself; only near vias.
                    let (mut n, mut ok) = (node, true);
                    for _ in 0..40 {
                        if n == NONE || back[n].0 == NONE {
                            ok &= n != void;
                            break;
                        }
                        ok &= n != void && back[n].1 != next;
                        n = back[n].0;
                    }
                    if ok {
                        best[next] = cost + p;
                        back[next] = (node, void);
                        heap.push(Item(cost + p, next));
                    }
                }
            }
            if found == NONE {
                return None;
            }
            todo.remove(&found);
            let mut path = vec![found];
            while back[*path.last().unwrap()].0 != NONE {
                path.push(back[*path.last().unwrap()].0);
            }
            path.reverse();
            for w in path.windows(2) {
                let void = back[w[1]].1;
                if state[w[1]] != 0 || void != NONE && state[void] == 1 {
                    return None; // the path crossed itself further back
                }
                tree.push((w[1], w[0]));
                state[w[1]] = 1;
                depth[w[1]] = depth[w[0]] + 1.0;
                if void != NONE {
                    voids.push(void);
                    state[void] = 2;
                }
            }
        }
        Some((tree, voids))
    }
}

fn main() {
    let mut text = String::new();
    std::io::stdin().read_to_string(&mut text).unwrap();
    let mut lines = text.lines();
    let mut row = || -> Vec<f64> {
        lines.next().unwrap().split_whitespace().map(|v| v.parse().unwrap()).collect()
    };
    let head = row();
    let (nx, nz, layers, rounds) =
        (head[0] as usize, head[1] as usize, head[2] as usize, head[3] as usize);
    let total = nx * nz * layers;
    let mut b = Board {
        nx,
        nz,
        layers,
        cut: HashSet::new(),
        pin: vec![NONE; total],
        exits: vec![vec![]; total],
        users: vec![vec![]; total],
        voids: vec![vec![]; total],
        history: vec![0.0; total],
    };
    let mut exit = vec![NONE; total];
    for _ in 0..row()[0] as usize {
        let e = row();
        exit[e[0] as usize] = (2.0 * e[0] - e[1]) as usize; // straight on, away from the port
        b.cut.insert((e[0] as usize, e[1] as usize));
        b.cut.insert((e[1] as usize, e[0] as usize));
    }
    let walls = row()[0] as usize;
    if walls > 0 {
        for n in row() {
            b.pin[n as usize] = WALL;
        }
    }
    let count = row()[0] as usize;
    let mut nets: Vec<Net> = vec![];
    for i in 0..count {
        let r = row();
        let pins: Vec<usize> = r[1..].iter().map(|&v| v as usize).collect();
        for &p in &pins {
            b.pin[p] = i;
            if exit[p] != NONE {
                b.exits[exit[p]].push(i);
            }
        }
        nets.push(Net { weight: r[0], hub: pins[0], ends: pins[1..].to_vec(), tree: vec![], voids: vec![] });
    }
    let mut clash = vec![];
    let (mut least, mut since) = (usize::MAX, 0);
    for r in 0..rounds {
        let pressure = 0.5 * 1.3f64.powi(r.min(12) as i32);
        for i in 0..count {
            let i = (i + r * 7) % count; // so that no net always chooses last
            let dust: Vec<usize> = nets[i].tree.iter().map(|t| t.0).collect();
            if !dust.is_empty()
                && r % 10 != 0
                && dust.iter().all(|&n| b.others(n, i, true) == 0)
                && nets[i].voids.iter().all(|&n| b.others(n, i, false) == 0)
            {
                continue;
            }
            for &n in &dust {
                b.users[n].retain(|&u| u != i);
            }
            for &n in &nets[i].voids {
                b.voids[n].retain(|&u| u != i);
            }
            if let Some((tree, voids)) = b.grow(i, &nets[i], pressure) {
                nets[i].tree = tree;
                nets[i].voids = voids;
            } // else keep the old way, or none, until the prices have changed
            for t in &nets[i].tree {
                b.users[t.0].push(i);
            }
            for &n in &nets[i].voids {
                b.voids[n].push(i);
            }
        }
        clash = (0..total)
            .filter(|&n| b.users[n].len() > 1 || b.users[n].iter().any(|&u| b.voids[n].iter().any(|&v| v != u)))
            .collect();
        if clash.is_empty() && nets.iter().all(|n| !n.tree.is_empty()) {
            for net in &nets {
                let parts: Vec<String> = net
                    .tree
                    .iter()
                    .map(|&(n, p)| format!("{n} {}", if p == NONE { -1 } else { p as i64 }))
                    .collect();
                println!("{}", parts.join(" "));
            }
            return;
        }
        if std::env::var_os("ROUTE_LOG").is_some() {
            eprintln!("round {r}: {} shared, {:?} without a way", clash.len(), (0..count).filter(|&i| nets[i].tree.is_empty()).collect::<Vec<_>>());
        }
        since = if clash.len() < least { 0 } else { since + 1 };
        least = least.min(clash.len());
        if since > 25 {
            break; // the ports are too close together somewhere
        }
        for &n in &clash {
            b.history[n] += 1.0;
        }
    }
    let mut who: Vec<usize> = clash.iter().flat_map(|&n| b.users[n].iter().chain(&b.voids[n]).copied().collect::<Vec<_>>()).collect();
    who.extend((0..count).filter(|&i| nets[i].tree.is_empty()));
    who.sort();
    who.dedup();
    let who: Vec<String> = who.iter().map(|v| v.to_string()).collect();
    println!("shared {} {}", clash.len(), who.join(" "));
    let at: Vec<String> = clash.iter().map(|v| v.to_string()).collect();
    println!("{}", at.join(" "));
}
