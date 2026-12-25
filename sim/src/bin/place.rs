//! Simulated annealing for console/floorplan.py, which describes the problem and its prices.
//!
//! stdin, whitespace separated:
//!   seconds threads seed area-price overlap-price
//!   modules M, then per module: turnable (0 or 1), ports P, 8 orientations of
//!     "size-x size-z parity-x parity-z gap-west gap-north gap-east gap-south" and P times "x z"
//!   nets N, then "weight K" and K times "module port": half the perimeter around the pins
//!   groups G, then "K" and K times "module port module port": the longest connection
//!   goals C, then "weight K" and K paths "constant T" with T times "factor group":
//!     the largest path sum, constants and factors in blocks
//! Module 0 stands at the south edge: nothing may reach beyond it.
//! stdout: per thread one line, best first: "cost overlap", then "x z orientation" per module.
use std::io::Read;
use std::time::Instant;

struct Side {
    size: [i32; 2],
    parity: [i32; 2],
    gap: [i32; 4],
    ports: Vec<[i32; 2]>,
}
struct Module {
    turnable: bool,
    sides: Vec<Side>,
}
struct Problem {
    area: f64,
    overlap: f64,
    modules: Vec<Module>,
    nets: Vec<(f64, Vec<(usize, usize)>)>,
    groups: Vec<Vec<[usize; 4]>>,
    goals: Vec<(f64, Vec<(f64, Vec<(f64, usize)>)>)>,
}
type Place = Vec<(i32, i32, usize)>;

struct Input<'a>(std::str::SplitWhitespace<'a>);
impl Input<'_> {
    fn f(&mut self) -> f64 {
        self.0.next().unwrap().parse().unwrap()
    }
    fn n(&mut self) -> usize {
        self.f() as usize
    }
    fn i(&mut self) -> i32 {
        self.f() as i32
    }
}

struct Random(u64);
impl Random {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }
    fn below(&mut self, n: i32) -> i32 {
        ((self.next() >> 20) % n as u64) as i32
    }
    fn unit(&mut self) -> f64 {
        (self.next() >> 11) as f64 / (1u64 << 53) as f64
    }
}

impl Problem {
    fn side(&self, p: &Place, m: usize) -> &Side {
        &self.modules[m].sides[p[m].2]
    }

    fn pin(&self, p: &Place, m: usize, port: usize) -> [i32; 2] {
        let o = self.side(p, m).ports[port];
        [p[m].0 + o[0], p[m].1 + o[1]]
    }

    fn overlap(&self, boxes: &[[i32; 4]]) -> i32 {
        let mut sum = 0;
        for (i, a) in boxes.iter().enumerate() {
            for b in &boxes[..i] {
                let w = a[2].min(b[2]) - a[0].max(b[0]);
                let d = a[3].min(b[3]) - a[1].max(b[1]);
                if w > 0 && d > 0 {
                    sum += w.min(d) * 8 + 40;
                }
            }
        }
        sum
    }

    fn boxes(&self, p: &Place) -> Vec<[i32; 4]> {
        (0..p.len())
            .map(|m| {
                let (s, (x, z, _)) = (self.side(p, m), p[m]);
                [x - s.gap[0], z - s.gap[1], x + s.size[0] + s.gap[2], z + s.size[1] + s.gap[3]]
            })
            .collect()
    }

    fn cost(&self, p: &Place) -> f64 {
        let mut sum = 0.0;
        for (weight, pins) in &self.nets {
            let (mut lo, mut hi) = ([i32::MAX; 2], [i32::MIN; 2]);
            for &(m, port) in pins {
                let c = self.pin(p, m, port);
                for k in 0..2 {
                    lo[k] = lo[k].min(c[k]);
                    hi[k] = hi[k].max(c[k]);
                }
            }
            sum += weight * (hi[0] - lo[0] + hi[1] - lo[1]) as f64;
        }
        let far: Vec<f64> = self
            .groups
            .iter()
            .map(|g| {
                g.iter()
                    .map(|&[m, a, n, b]| {
                        let (a, b) = (self.pin(p, m, a), self.pin(p, n, b));
                        ((a[0] - b[0]).abs() + (a[1] - b[1]).abs()) as f64
                    })
                    .fold(0.0, f64::max)
            })
            .collect();
        for (weight, paths) in &self.goals {
            sum += weight
                * paths
                    .iter()
                    .map(|(c, terms)| c + terms.iter().map(|&(f, g)| f * far[g]).sum::<f64>())
                    .fold(f64::MIN, f64::max);
        }
        let front = p[0].1 + self.side(p, 0).size[1];
        for m in 1..p.len() {
            sum += 60.0 * (p[m].1 + self.side(p, m).size[1] - front).max(0) as f64;
        }
        let boxes = self.boxes(p);
        let w = boxes.iter().map(|b| b[2]).max().unwrap() - boxes.iter().map(|b| b[0]).min().unwrap();
        let d = boxes.iter().map(|b| b[3]).max().unwrap() - boxes.iter().map(|b| b[1]).min().unwrap();
        sum + self.area * (w * d) as f64 + self.overlap * self.overlap(&boxes) as f64
    }

    fn snap(&self, m: usize, x: i32, z: i32, side: usize) -> (i32, i32, usize) {
        let p = self.modules[m].sides[side].parity;
        (x + (x + p[0]).rem_euclid(2), z + (z + p[1]).rem_euclid(2), side)
    }

    fn anneal(&self, seed: u64, seconds: f64) -> (f64, i32, Place) {
        let mut r = Random(seed.wrapping_mul(0x9E3779B97F4A7C15) | 1);
        for _ in 0..20 {
            r.next();
        }
        let n = self.modules.len();
        let mut now: Place = (0..n)
            .map(|m| {
                let side = if self.modules[m].turnable { r.below(8) as usize } else { 0 };
                self.snap(m, 500 + r.below(150), 500 + r.below(150), side)
            })
            .collect();
        let mut cost = self.cost(&now);
        let (mut best, mut best_cost) = (now.clone(), cost);
        let begin = Instant::now();
        let mut left = 1.0;
        let mut heat = 0.0;
        for round in 0u64.. {
            if round % 256 == 0 {
                left = 1.0 - begin.elapsed().as_secs_f64() / seconds;
                if left <= 0.0 {
                    break;
                }
                heat = 1500.0 * left.powi(4) + 0.3;
            }
            let old = now.clone();
            let m = r.below(n as i32) as usize;
            let (x, z, side) = now[m];
            let kind = r.unit();
            if kind < 0.7 {
                let reach = 2 + (60.0 * left * left) as i32;
                let (dx, dz) = (r.below(2 * reach + 1) - reach, r.below(2 * reach + 1) - reach);
                now[m] = self.snap(m, x + dx, z + dz, side);
            } else if kind < 0.85 {
                if self.modules[m].turnable {
                    // Turn around the middle.
                    let new = r.below(8) as usize;
                    let (a, b) = (self.modules[m].sides[side].size, self.modules[m].sides[new].size);
                    now[m] = self.snap(m, x + (a[0] - b[0]) / 2, z + (a[1] - b[1]) / 2, new);
                }
            } else if kind < 0.95 {
                let k = r.below(n as i32) as usize;
                let (a, b) = (now[m], now[k]);
                now[m] = self.snap(m, b.0, b.1, a.2);
                now[k] = self.snap(k, a.0, a.1, b.2);
            } else {
                // Shift everything on one side of the module, to open or close a gap.
                let (axis, by) = (r.below(2), 2 * (r.below(9) - 4));
                for p in now.iter_mut() {
                    if axis == 0 && p.0 > x {
                        p.0 += by;
                    } else if axis == 1 && p.1 > z {
                        p.1 += by;
                    }
                }
            }
            let new = self.cost(&now);
            if new <= cost || r.unit() < ((cost - new) / heat).exp() {
                cost = new;
                if cost < best_cost {
                    (best, best_cost) = (now.clone(), cost);
                }
            } else {
                now = old;
            }
        }
        let over = self.overlap(&self.boxes(&best));
        (best_cost, over, best)
    }
}

fn main() {
    let mut text = String::new();
    std::io::stdin().read_to_string(&mut text).unwrap();
    let mut t = Input(text.split_whitespace());
    let (seconds, threads, seed) = (t.f(), t.n(), t.n());
    let (area, overlap) = (t.f(), t.f());
    let modules = (0..t.n())
        .map(|_| {
            let (turnable, ports) = (t.n() == 1, t.n());
            let sides = (0..8)
                .map(|_| Side {
                    size: [t.i(), t.i()],
                    parity: [t.i(), t.i()],
                    gap: [t.i(), t.i(), t.i(), t.i()],
                    ports: (0..ports).map(|_| [t.i(), t.i()]).collect(),
                })
                .collect();
            Module { turnable, sides }
        })
        .collect();
    let nets = (0..t.n())
        .map(|_| {
            let weight = t.f();
            (weight, (0..t.n()).map(|_| (t.n(), t.n())).collect())
        })
        .collect();
    let groups = (0..t.n())
        .map(|_| (0..t.n()).map(|_| [t.n(), t.n(), t.n(), t.n()]).collect())
        .collect();
    let goals = (0..t.n())
        .map(|_| {
            let weight = t.f();
            let paths = (0..t.n())
                .map(|_| {
                    let c = t.f();
                    (c, (0..t.n()).map(|_| (t.f(), t.n())).collect())
                })
                .collect();
            (weight, paths)
        })
        .collect();
    let problem = Problem { area, overlap, modules, nets, groups, goals };
    let mut found: Vec<_> = std::thread::scope(|s| {
        let runs: Vec<_> = (0..threads)
            .map(|k| {
                let p = &problem;
                s.spawn(move || p.anneal((seed * 1000 + k + 1) as u64, seconds))
            })
            .collect();
        runs.into_iter().map(|r| r.join().unwrap()).collect()
    });
    found.sort_by(|a, b| a.0.total_cmp(&b.0));
    for (cost, over, place) in found {
        let words: Vec<String> = place.iter().map(|(x, z, o)| format!("{x} {z} {o}")).collect();
        println!("{cost} {over} {}", words.join(" "));
    }
}
