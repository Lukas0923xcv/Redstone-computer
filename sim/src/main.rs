//! Reads one command per line on stdin and answers each with one line on stdout.
//!
//!   load PATH X Y Z      new world, paste the schematic with its minimum corner at X Y Z
//!   init MAX             update every block, tick until idle; answers the tick count
//!   compile              switch from the reference engine to Redpiler (after init)
//!   use X Y Z            right-click a lever or button
//!   tick N               advance N redstone ticks
//!   get X Y Z ...        power level 0-15 of each position
//!   settle MAX X Y Z ... tick until idle; answers total ticks, then the last tick at
//!                        which each position changed (0 = never)
//!   trace N X Y Z ...    N ticks; one hex string of N+1 levels per position
//!   burnout              highest number of times one torch switched off within 30 redstone
//!                        ticks since load, and where (reference engine only)
//!   activity             cell count, then "x y z changes ..." of block state changes since load or the last
//!                        `activity` (reference engine only)
//!   dump                 "count", then one line "x y z state [output]" per non-air block
use mchprs_blocks::BlockPos;
use mchprs_blocks::block_entities::BlockEntity;
use mchprs_blocks::blocks::Block;
use mchprs_redpiler::{Compiler, CompilerOptions};
use mchprs_schematic::{load_schematic, paste_clipboard};
use mchprs_world::storage::Chunk;
use mchprs_world::testing::TestWorld;
use mchprs_world::{TickEntry, TickPriority, World};
use std::collections::{HashMap, HashSet, VecDeque};
use std::io::{BufRead, Write};
use std::path::Path;

/// Vanilla torches burn out when they switch off 8 times in 60 game ticks. MCHPRS does not
/// model that, so the reference engine records it here.
struct SimWorld {
    inner: TestWorld,
    /// Keyed by absolute due tick and priority; the sequence number keeps insertion order.
    queue: std::collections::BTreeMap<(u64, TickPriority, u64), BlockPos>,
    pending: HashSet<BlockPos>,
    now: u64,
    seq: u64,
    torch_off: HashMap<BlockPos, VecDeque<u64>>,
    worst: (usize, BlockPos),
    /// Block state changes since the last `activity`, the work a real server would have.
    changes: HashMap<BlockPos, u64>,
}

impl World for SimWorld {
    fn get_block_raw(&self, pos: BlockPos) -> u32 {
        if pos.y < 0 || pos.y >= self.inner.y_size * 16 {
            return 0;
        }
        self.inner.get_block_raw(pos)
    }
    fn set_block_raw(&mut self, pos: BlockPos, block: u32) -> bool {
        if matches!(
            Block::from_id(block),
            Block::RedstoneTorch { lit: false } | Block::RedstoneWallTorch { lit: false, .. }
        ) {
            let log = self.torch_off.entry(pos).or_default();
            log.push_back(self.now);
            while log.front().is_some_and(|t| t + 30 < self.now) {
                log.pop_front();
            }
            if log.len() > self.worst.0 {
                self.worst = (log.len(), pos);
            }
        }
        *self.changes.entry(pos).or_default() += 1;
        self.inner.set_block_raw(pos, block)
    }
    fn delete_block_entity(&mut self, pos: BlockPos) {
        self.inner.delete_block_entity(pos)
    }
    fn get_block_entity(&self, pos: BlockPos) -> Option<&BlockEntity> {
        self.inner.get_block_entity(pos)
    }
    fn set_block_entity(&mut self, pos: BlockPos, e: BlockEntity) {
        self.inner.set_block_entity(pos, e)
    }
    fn get_chunk(&self, x: i32, z: i32) -> Option<&Chunk> {
        self.inner.get_chunk(x, z)
    }
    fn get_chunk_mut(&mut self, x: i32, z: i32) -> Option<&mut Chunk> {
        self.inner.get_chunk_mut(x, z)
    }
    fn schedule_tick(&mut self, pos: BlockPos, delay: u32, priority: TickPriority) {
        self.seq += 1;
        self.queue
            .insert((self.now + delay as u64, priority, self.seq), pos);
        self.pending.insert(pos);
    }
    fn pending_tick_at(&mut self, pos: BlockPos) -> bool {
        self.pending.contains(&pos)
    }
}

struct Sim {
    world: SimWorld,
    lo: BlockPos,
    hi: BlockPos,
    compiler: Option<Compiler>,
}

impl Sim {
    fn load(path: &str, o: BlockPos) -> Result<Sim, String> {
        let mut cb = load_schematic(Path::new(path)).map_err(|e| e.to_string())?;
        (cb.offset_x, cb.offset_y, cb.offset_z) = (0, 0, 0);
        let hi = o + BlockPos::new(cb.size_x as i32, cb.size_y as i32, cb.size_z as i32);
        let chunks = |v: i32| (v + 1) / 16 + 1;
        let mut world = SimWorld {
            inner: TestWorld::new(chunks(hi.x), chunks(hi.y), chunks(hi.z)),
            queue: Default::default(),
            pending: Default::default(),
            now: 0,
            seq: 0,
            torch_off: Default::default(),
            worst: (0, o),
            changes: Default::default(),
        };
        paste_clipboard(&mut world, &cb, o, true);
        world.torch_off.clear();
        world.worst = (0, o);
        Ok(Sim { world, lo: o, hi, compiler: None })
    }

    fn positions(&self) -> Vec<BlockPos> {
        let mut v = vec![];
        for y in self.lo.y..self.hi.y {
            for z in self.lo.z..self.hi.z {
                for x in self.lo.x..self.hi.x {
                    let p = BlockPos::new(x, y, z);
                    if self.world.get_block_raw(p) != 0 {
                        v.push(p);
                    }
                }
            }
        }
        v
    }

    fn idle(&mut self) -> bool {
        match &mut self.compiler {
            Some(c) => !c.has_pending_ticks(),
            None => self.world.queue.is_empty(),
        }
    }

    fn tick(&mut self) {
        if let Some(c) = &mut self.compiler {
            c.tick();
            c.flush(&mut self.world);
            return;
        }
        self.world.now += 1;
        let now = self.world.now;
        while let Some((&key, &pos)) = self.world.queue.first_key_value() {
            if key.0 > now {
                break;
            }
            self.world.queue.remove(&key);
            self.world.pending.remove(&pos);
            mchprs_redstone::tick(self.world.get_block(pos), &mut self.world, pos);
        }
    }

    fn use_block(&mut self, pos: BlockPos) {
        if let Some(c) = &mut self.compiler {
            c.on_use_block(pos);
            c.flush(&mut self.world);
        } else {
            mchprs_redstone::on_use(self.world.get_block(pos), &mut self.world, pos);
        }
    }

    fn level(&self, pos: BlockPos) -> u8 {
        let on = |b: bool| if b { 15 } else { 0 };
        match self.world.get_block(pos) {
            Block::RedstoneWire(w) => w.power,
            Block::Repeater(r) => on(r.powered),
            Block::Comparator(_) => match self.world.get_block_entity(pos) {
                Some(BlockEntity::Comparator { output_strength }) => *output_strength,
                _ => 0,
            },
            Block::RedstoneTorch { lit }
            | Block::RedstoneWallTorch { lit, .. }
            | Block::RedstoneLamp { lit } => on(lit),
            Block::Lever { powered, .. } | Block::StoneButton { powered, .. } => on(powered),
            _ => 0,
        }
    }

    fn compile(&mut self) {
        let ticks: Vec<TickEntry> = self
            .world
            .queue
            .iter()
            .map(|(k, p)| TickEntry {
                ticks_left: (k.0 - self.world.now) as u32,
                tick_priority: k.1,
                pos: *p,
            })
            .collect();
        let mut c = Compiler::default();
        let w = &self.world.inner;
        let hi = BlockPos::new(w.x_size * 16 - 1, w.y_size * 16 - 1, w.z_size * 16 - 1);
        let opts = CompilerOptions::default();
        c.compile(&self.world, (BlockPos::zero(), hi), opts, ticks, Default::default());
        self.compiler = Some(c);
    }
}

fn state_string(b: Block) -> String {
    let props: Vec<String> = b.properties().iter().map(|(k, v)| format!("{k}={v}")).collect();
    if props.is_empty() {
        format!("minecraft:{}", b.get_name())
    } else {
        format!("minecraft:{}[{}]", b.get_name(), props.join(","))
    }
    .replace("minecraft:minecraft:", "minecraft:")
}

fn run(sim: &mut Option<Sim>, line: &str) -> Result<String, String> {
    let w: Vec<&str> = line.split_whitespace().collect();
    let int = |i: usize| -> Result<i32, String> {
        w.get(i).ok_or("missing argument")?.parse().map_err(|_| format!("bad number in: {line}"))
    };
    let points = |from: usize| -> Result<Vec<BlockPos>, String> {
        (from..w.len())
            .step_by(3)
            .map(|i| Ok(BlockPos::new(int(i)?, int(i + 1)?, int(i + 2)?)))
            .collect()
    };
    if w[0] == "load" {
        *sim = Some(Sim::load(w[1], points(2)?[0])?);
        return Ok("ok".into());
    }
    let s = sim.as_mut().ok_or("nothing loaded")?;
    Ok(match w[0] {
        "init" => {
            for p in s.positions() {
                mchprs_redstone::update(s.world.get_block(p), &mut s.world, p);
            }
            let mut n = 0;
            while !s.idle() {
                s.tick();
                n += 1;
                if n > int(1)? {
                    return Err(format!("not idle after {n} ticks"));
                }
            }
            s.world.torch_off.clear();
            s.world.worst = (0, s.lo);
            n.to_string()
        }
        "compile" => {
            s.compile();
            "ok".into()
        }
        "use" => {
            s.use_block(points(1)?[0]);
            "ok".into()
        }
        "tick" => {
            for _ in 0..int(1)? {
                s.tick();
            }
            "ok".into()
        }
        "get" => {
            let v: Vec<String> = points(1)?.iter().map(|p| s.level(*p).to_string()).collect();
            v.join(" ")
        }
        "settle" => {
            let pts = points(2)?;
            let mut prev: Vec<u8> = pts.iter().map(|p| s.level(*p)).collect();
            let mut last = vec![0; pts.len()];
            let mut n = 0;
            while !s.idle() {
                s.tick();
                n += 1;
                if n > int(1)? {
                    return Err(format!("not idle after {n} ticks"));
                }
                for (i, p) in pts.iter().enumerate() {
                    let l = s.level(*p);
                    if l != prev[i] {
                        prev[i] = l;
                        last[i] = n;
                    }
                }
            }
            let mut out = vec![n.to_string()];
            out.extend(last.iter().map(|t| t.to_string()));
            out.join(" ")
        }
        "trace" => {
            let pts = points(2)?;
            let mut out = vec![String::new(); pts.len()];
            for t in 0..=int(1)? {
                if t > 0 {
                    s.tick();
                }
                for (i, p) in pts.iter().enumerate() {
                    out[i].push(char::from_digit(s.level(*p) as u32, 16).unwrap());
                }
            }
            out.join(" ")
        }
        "activity" => {
            let v: Vec<String> =
                s.world.changes.drain().map(|(p, n)| format!("{} {} {} {n}", p.x, p.y, p.z)).collect();
            format!("{} {}", v.len(), v.join(" "))
        }
        "burnout" => format!("{} {} {} {}", s.world.worst.0, s.world.worst.1.x, s.world.worst.1.y, s.world.worst.1.z),
        "dump" => {
            let v: Vec<String> = s
                .positions()
                .iter()
                .map(|p| {
                    let b = s.world.get_block(*p);
                    let tail = if matches!(b, Block::Comparator(_)) { format!(" {}", s.level(*p)) } else { String::new() };
                    format!("{} {} {} {}{}", p.x, p.y, p.z, state_string(b), tail)
                })
                .collect();
            format!("{}\n{}", v.len(), v.join("\n"))
        }
        _ => return Err(format!("unknown command: {line}")),
    })
}

fn main() {
    let mut sim = None;
    let stdout = std::io::stdout();
    let mut out = std::io::BufWriter::new(stdout.lock());
    for line in std::io::stdin().lock().lines() {
        let line = line.unwrap();
        if line == "flush" {
            out.flush().unwrap();
            continue;
        }
        match run(&mut sim, &line) {
            Ok(a) => writeln!(out, "{a}").unwrap(),
            Err(e) => writeln!(out, "error {e}").unwrap(),
        }
    }
}
