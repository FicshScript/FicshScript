// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import math
import time

const nb_pi = 3.141592653589793
const nb_solar_mass = 4.0 * nb_pi * nb_pi
const nb_days_per_year = 365.24

struct Body {
mut:
	x    f64
	y    f64
	z    f64
	vx   f64
	vy   f64
	vz   f64
	mass f64
}

fn init_bodies() []Body {
	mut b := [
		Body{0, 0, 0, 0, 0, 0, nb_solar_mass},
		Body{
			4.84143144246472090e+00, -1.16032004402742839e+00, -1.03622044471123109e-01,
			1.66007664274403694e-03 * nb_days_per_year,
			7.69901118419740425e-03 * nb_days_per_year,
			-6.90460016972063023e-05 * nb_days_per_year,
			9.54791938424326609e-04 * nb_solar_mass,
		},
		Body{
			8.34336671824457987e+00, 4.12479856412430479e+00, -4.03523417114321381e-01,
			-2.76742510726862411e-03 * nb_days_per_year,
			4.99852801234917238e-03 * nb_days_per_year,
			2.30417297573763929e-05 * nb_days_per_year,
			2.85885980666130812e-04 * nb_solar_mass,
		},
		Body{
			1.28943695621391310e+01, -1.51111514016986312e+01, -2.23307578892655734e-01,
			2.96460137564761618e-03 * nb_days_per_year,
			2.37847173959480950e-03 * nb_days_per_year,
			-2.96589568540237556e-05 * nb_days_per_year,
			4.36624404335156298e-05 * nb_solar_mass,
		},
		Body{
			1.53796971148509165e+01, -2.59193146099879641e+01, 1.79258772950371181e-01,
			2.68067772490389322e-03 * nb_days_per_year,
			1.62824170038242295e-03 * nb_days_per_year,
			-9.51592254519715870e-05 * nb_days_per_year,
			5.15138902046611451e-05 * nb_solar_mass,
		},
	]
	mut px := f64(0.0)
	mut py := f64(0.0)
	mut pz := f64(0.0)
	for i in 0 .. 5 {
		px += b[i].vx * b[i].mass
		py += b[i].vy * b[i].mass
		pz += b[i].vz * b[i].mass
	}
	b[0].vx = -px / nb_solar_mass
	b[0].vy = -py / nb_solar_mass
	b[0].vz = -pz / nb_solar_mass
	return b
}

@[noinline]
fn advance_nbody(mut b []Body, steps int, dt f64) {
	for _ in 0 .. steps {
		for i := 0; i < 5; i++ {
			for j := i + 1; j < 5; j++ {
				dx := b[i].x - b[j].x
				dy := b[i].y - b[j].y
				dz := b[i].z - b[j].z
				d2 := dx * dx + dy * dy + dz * dz
				dist := math.sqrt(d2)
				mag := dt / (d2 * dist)
				mi := b[i].mass * mag
				mj := b[j].mass * mag
				b[i].vx -= dx * mj
				b[i].vy -= dy * mj
				b[i].vz -= dz * mj
				b[j].vx += dx * mi
				b[j].vy += dy * mi
				b[j].vz += dz * mi
			}
		}
		for k in 0 .. 5 {
			b[k].x += dt * b[k].vx
			b[k].y += dt * b[k].vy
			b[k].z += dt * b[k].vz
		}
	}
}

fn energy(b []Body) f64 {
	mut e := f64(0.0)
	for i := 0; i < 5; i++ {
		e += 0.5 * b[i].mass * (b[i].vx * b[i].vx + b[i].vy * b[i].vy + b[i].vz * b[i].vz)
		for j := i + 1; j < 5; j++ {
			dx := b[i].x - b[j].x
			dy := b[i].y - b[j].y
			dz := b[i].z - b[j].z
			dist := math.sqrt(dx * dx + dy * dy + dz * dz)
			e -= (b[i].mass * b[j].mass) / dist
		}
	}
	return e
}

fn main() {
	mut bodies := init_bodies()
	sw := time.new_stopwatch()
	advance_nbody(mut bodies, 2000000, 0.01)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6
	e := energy(bodies)
	chk_i := i64(e * 100000000.0)
	println('time_ms=${ms:.3f} checksum=${chk_i}')
}
