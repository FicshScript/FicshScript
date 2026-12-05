// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

const NB_PI: f64 = 3.141592653589793;
const NB_SOLAR_MASS: f64 = 4.0 * NB_PI * NB_PI;
const NB_DAYS_PER_YEAR: f64 = 365.24;

#[derive(Clone, Copy)]
struct Body {
    x: f64,
    y: f64,
    z: f64,
    vx: f64,
    vy: f64,
    vz: f64,
    mass: f64,
}

fn init_bodies() -> [Body; 5] {
    let mut b = [
        Body { x: 0.0, y: 0.0, z: 0.0, vx: 0.0, vy: 0.0, vz: 0.0, mass: NB_SOLAR_MASS },
        Body {
            x: 4.84143144246472090e+00, y: -1.16032004402742839e+00, z: -1.03622044471123109e-01,
            vx: 1.66007664274403694e-03 * NB_DAYS_PER_YEAR,
            vy: 7.69901118419740425e-03 * NB_DAYS_PER_YEAR,
            vz: -6.90460016972063023e-05 * NB_DAYS_PER_YEAR,
            mass: 9.54791938424326609e-04 * NB_SOLAR_MASS,
        },
        Body {
            x: 8.34336671824457987e+00, y: 4.12479856412430479e+00, z: -4.03523417114321381e-01,
            vx: -2.76742510726862411e-03 * NB_DAYS_PER_YEAR,
            vy: 4.99852801234917238e-03 * NB_DAYS_PER_YEAR,
            vz: 2.30417297573763929e-05 * NB_DAYS_PER_YEAR,
            mass: 2.85885980666130812e-04 * NB_SOLAR_MASS,
        },
        Body {
            x: 1.28943695621391310e+01, y: -1.51111514016986312e+01, z: -2.23307578892655734e-01,
            vx: 2.96460137564761618e-03 * NB_DAYS_PER_YEAR,
            vy: 2.37847173959480950e-03 * NB_DAYS_PER_YEAR,
            vz: -2.96589568540237556e-05 * NB_DAYS_PER_YEAR,
            mass: 4.36624404335156298e-05 * NB_SOLAR_MASS,
        },
        Body {
            x: 1.53796971148509165e+01, y: -2.59193146099879641e+01, z: 1.79258772950371181e-01,
            vx: 2.68067772490389322e-03 * NB_DAYS_PER_YEAR,
            vy: 1.62824170038242295e-03 * NB_DAYS_PER_YEAR,
            vz: -9.51592254519715870e-05 * NB_DAYS_PER_YEAR,
            mass: 5.15138902046611451e-05 * NB_SOLAR_MASS,
        },
    ];
    let (mut px, mut py, mut pz) = (0.0, 0.0, 0.0);
    for body in b.iter() {
        px += body.vx * body.mass;
        py += body.vy * body.mass;
        pz += body.vz * body.mass;
    }
    b[0].vx = -px / NB_SOLAR_MASS;
    b[0].vy = -py / NB_SOLAR_MASS;
    b[0].vz = -pz / NB_SOLAR_MASS;
    b
}

#[inline(never)]
fn advance_nbody(b: &mut [Body; 5], steps: usize, dt: f64) {
    for _ in 0..steps {
        for i in 0..5 {
            for j in (i + 1)..5 {
                let dx = b[i].x - b[j].x;
                let dy = b[i].y - b[j].y;
                let dz = b[i].z - b[j].z;
                let d2 = dx * dx + dy * dy + dz * dz;
                let dist = d2.sqrt();
                let mag = dt / (d2 * dist);
                let mi = b[i].mass * mag;
                let mj = b[j].mass * mag;
                b[i].vx -= dx * mj;
                b[i].vy -= dy * mj;
                b[i].vz -= dz * mj;
                b[j].vx += dx * mi;
                b[j].vy += dy * mi;
                b[j].vz += dz * mi;
            }
        }
        for k in 0..5 {
            b[k].x += dt * b[k].vx;
            b[k].y += dt * b[k].vy;
            b[k].z += dt * b[k].vz;
        }
    }
}

fn energy(b: &[Body; 5]) -> f64 {
    let mut e = 0.0;
    for i in 0..5 {
        e += 0.5 * b[i].mass * (b[i].vx * b[i].vx + b[i].vy * b[i].vy + b[i].vz * b[i].vz);
        for j in (i + 1)..5 {
            let dx = b[i].x - b[j].x;
            let dy = b[i].y - b[j].y;
            let dz = b[i].z - b[j].z;
            let dist = (dx * dx + dy * dy + dz * dz).sqrt();
            e -= (b[i].mass * b[j].mass) / dist;
        }
    }
    e
}

fn main() {
    let mut bodies = init_bodies();
    let t0 = Instant::now();
    advance_nbody(&mut bodies, 2_000_000, 0.01);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let e = energy(&bodies);
    let chk_i = (e * 100_000_000.0) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk_i);
}
