// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[derive(Clone, Copy, Default)]
struct Entity {
    x: f64,
    y: f64,
    vx: f64,
    vy: f64,
    hp: i64,
    tag: u32,
}

#[derive(Clone, Copy, Default)]
struct Handle {
    idx: u32,
    gen: u32,
}

struct Pool {
    data: Vec<Entity>,
    gens: Vec<u32>,
    alive: Vec<u8>,
    cap: usize,
    count: usize,
    next_free: usize,
}

impl Pool {
    fn new(cap: usize) -> Self {
        Self {
            data: vec![Entity::default(); cap],
            gens: vec![1u32; cap],
            alive: vec![0u8; cap],
            cap,
            count: 0,
            next_free: 0,
        }
    }

    fn insert(&mut self, val: Entity) -> Handle {
        if self.count >= self.cap {
            return Handle::default();
        }
        let start = if self.next_free < self.cap { self.next_free } else { 0 };
        for i in start..self.cap {
            if self.alive[i] == 0 {
                self.alive[i] = 1;
                self.data[i] = val;
                self.count += 1;
                self.next_free = if i + 1 >= self.cap { 0 } else { i + 1 };
                return Handle { idx: i as u32, gen: self.gens[i] };
            }
        }
        for i in 0..start {
            if self.alive[i] == 0 {
                self.alive[i] = 1;
                self.data[i] = val;
                self.count += 1;
                self.next_free = i + 1;
                return Handle { idx: i as u32, gen: self.gens[i] };
            }
        }
        Handle::default()
    }

    #[inline(always)]
    fn get_mut(&mut self, h: Handle) -> Option<&mut Entity> {
        let i = h.idx as usize;
        if h.gen == 0 || i >= self.cap {
            return None;
        }
        if self.alive[i] == 0 || self.gens[i] != h.gen {
            return None;
        }
        Some(&mut self.data[i])
    }

    fn remove(&mut self, h: Handle) -> bool {
        let i = h.idx as usize;
        if h.gen == 0 || i >= self.cap {
            return false;
        }
        if self.alive[i] == 0 || self.gens[i] != h.gen {
            return false;
        }
        self.alive[i] = 0;
        let mut ng = self.gens[i].wrapping_add(1);
        if ng == 0 {
            ng = 1;
        }
        self.gens[i] = ng;
        self.count -= 1;
        if i < self.next_free {
            self.next_free = i;
        }
        true
    }
}

#[inline(never)]
fn run_ecs_sim(cap: usize, n_live: usize, ticks: usize) -> i64 {
    let mut p = Pool::new(cap);
    let mut active = vec![Handle::default(); n_live];
    let mut stale = [Handle::default(); 200];

    for i in 0..n_live {
        let e = Entity {
            x: (i as f64) * 0.5,
            y: (i as f64) * 0.25,
            vx: 0.125,
            vy: -0.0625,
            hp: 100 + ((i & 63) as i64),
            tag: (i & 255) as u32,
        };
        active[i] = p.insert(e);
    }

    let mut valid_cnt: i64 = 0;
    let mut stale_ok: i64 = 0;
    for t in 0..ticks {
        for k in 0..2000 {
            let slot = (k * 19 + t * 31) % n_live;
            if k < 200 {
                stale[k] = active[slot];
            }
            p.remove(active[slot]);
        }
        for k in 0..2000 {
            let slot = (k * 19 + t * 31) % n_live;
            let e = Entity {
                x: (t as f64) * 0.25,
                y: (k as f64) * 0.5,
                vx: 0.25,
                vy: 0.125,
                hp: 50 + ((k & 31) as i64),
                tag: ((t + k) & 255) as u32,
            };
            active[slot] = p.insert(e);
        }
        for &sh in stale.iter() {
            if p.get_mut(sh).is_none() {
                stale_ok += 1;
            }
        }
        for &ah in active.iter() {
            if let Some(ep) = p.get_mut(ah) {
                ep.x += ep.vx;
                ep.y += ep.vy;
                ep.hp += 1;
                valid_cnt += 1;
            }
        }
    }

    let mut hp_sum: i64 = 0;
    for &ah in active.iter() {
        if let Some(ep) = p.get_mut(ah) {
            hp_sum += ep.hp + (ep.x as i64);
        }
    }
    hp_sum + valid_cnt + stale_ok
}

fn main() {
    let t0 = Instant::now();
    let chk = run_ecs_sim(65536, 40000, 400);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
