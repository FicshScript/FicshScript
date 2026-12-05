// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

package main

import (
	"fmt"
	"math"
	"time"
)

const (
	nbPI          = 3.141592653589793
	nbSolarMass   = 4.0 * nbPI * nbPI
	nbDaysPerYear = 365.24
)

type Body struct {
	x, y, z, vx, vy, vz, mass float64
}

func initBodies(b *[5]Body) {
	b[0] = Body{0, 0, 0, 0, 0, 0, nbSolarMass}
	b[1] = Body{
		4.84143144246472090e+00, -1.16032004402742839e+00, -1.03622044471123109e-01,
		1.66007664274403694e-03 * nbDaysPerYear,
		7.69901118419740425e-03 * nbDaysPerYear,
		-6.90460016972063023e-05 * nbDaysPerYear,
		9.54791938424326609e-04 * nbSolarMass,
	}
	b[2] = Body{
		8.34336671824457987e+00, 4.12479856412430479e+00, -4.03523417114321381e-01,
		-2.76742510726862411e-03 * nbDaysPerYear,
		4.99852801234917238e-03 * nbDaysPerYear,
		2.30417297573763929e-05 * nbDaysPerYear,
		2.85885980666130812e-04 * nbSolarMass,
	}
	b[3] = Body{
		1.28943695621391310e+01, -1.51111514016986312e+01, -2.23307578892655734e-01,
		2.96460137564761618e-03 * nbDaysPerYear,
		2.37847173959480950e-03 * nbDaysPerYear,
		-2.96589568540237556e-05 * nbDaysPerYear,
		4.36624404335156298e-05 * nbSolarMass,
	}
	b[4] = Body{
		1.53796971148509165e+01, -2.59193146099879641e+01, 1.79258772950371181e-01,
		2.68067772490389322e-03 * nbDaysPerYear,
		1.62824170038242295e-03 * nbDaysPerYear,
		-9.51592254519715870e-05 * nbDaysPerYear,
		5.15138902046611451e-05 * nbSolarMass,
	}
	var px, py, pz float64
	for i := 0; i < 5; i++ {
		px += b[i].vx * b[i].mass
		py += b[i].vy * b[i].mass
		pz += b[i].vz * b[i].mass
	}
	b[0].vx = -px / nbSolarMass
	b[0].vy = -py / nbSolarMass
	b[0].vz = -pz / nbSolarMass
}

//go:noinline
func advanceNbody(b *[5]Body, steps int, dt float64) {
	for s := 0; s < steps; s++ {
		for i := 0; i < 5; i++ {
			for j := i + 1; j < 5; j++ {
				dx := b[i].x - b[j].x
				dy := b[i].y - b[j].y
				dz := b[i].z - b[j].z
				d2 := dx*dx + dy*dy + dz*dz
				dist := math.Sqrt(d2)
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
		for k := 0; k < 5; k++ {
			b[k].x += dt * b[k].vx
			b[k].y += dt * b[k].vy
			b[k].z += dt * b[k].vz
		}
	}
}

func energy(b *[5]Body) float64 {
	var e float64
	for i := 0; i < 5; i++ {
		e += 0.5 * b[i].mass * (b[i].vx*b[i].vx + b[i].vy*b[i].vy + b[i].vz*b[i].vz)
		for j := i + 1; j < 5; j++ {
			dx := b[i].x - b[j].x
			dy := b[i].y - b[j].y
			dz := b[i].z - b[j].z
			dist := math.Sqrt(dx*dx + dy*dy + dz*dz)
			e -= (b[i].mass * b[j].mass) / dist
		}
	}
	return e
}

func main() {
	var bodies [5]Body
	initBodies(&bodies)
	t0 := time.Now()
	advanceNbody(&bodies, 2000000, 0.01)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6
	e := energy(&bodies)
	chkI := int64(e * 100000000.0)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chkI)
}
