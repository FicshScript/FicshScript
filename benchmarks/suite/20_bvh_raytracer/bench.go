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

type Vec3 struct{ x, y, z float64 }
type Ray struct{ ox, oy, oz, dx, dy, dz, ix, iy, iz float64 }
type Sphere struct {
	cx, cy, cz, r, ar, ag, ab float64
	mat                       int64
}
type BVHNode struct {
	minX, minY, minZ, maxX, maxY, maxZ float64
	left, right, start, count          int32
}
type Hit struct {
	t          float64
	obj        int32
	nx, ny, nz float64
}

func fmin2(a, b float64) float64 {
	if a < b {
		return a
	}
	return b
}

func fmax2(a, b float64) float64 {
	if a > b {
		return a
	}
	return b
}

func v3Norm(a Vec3) Vec3 {
	inv := 1.0 / math.Sqrt(a.x*a.x+a.y*a.y+a.z*a.z)
	return Vec3{a.x * inv, a.y * inv, a.z * inv}
}

func makeRay(o, dIn Vec3) Ray {
	d := v3Norm(dIn)
	ix, iy, iz := 1.0e30, 1.0e30, 1.0e30
	if math.Abs(d.x) > 1.0e-12 {
		ix = 1.0 / d.x
	}
	if math.Abs(d.y) > 1.0e-12 {
		iy = 1.0 / d.y
	}
	if math.Abs(d.z) > 1.0e-12 {
		iz = 1.0 / d.z
	}
	return Ray{o.x, o.y, o.z, d.x, d.y, d.z, ix, iy, iz}
}

func buildBVH(spheres []Sphere, idx []int32, nodes []BVHNode, nextNode *int32, start, count int32) int32 {
	ni := *nextNode
	*nextNode++

	bminX, bminY, bminZ := 1.0e30, 1.0e30, 1.0e30
	bmaxX, bmaxY, bmaxZ := -1.0e30, -1.0e30, -1.0e30
	cminX, cminY, cminZ := 1.0e30, 1.0e30, 1.0e30
	cmaxX, cmaxY, cmaxZ := -1.0e30, -1.0e30, -1.0e30

	for k := int32(0); k < count; k++ {
		s := spheres[idx[start+k]]
		bminX = fmin2(bminX, s.cx-s.r)
		bmaxX = fmax2(bmaxX, s.cx+s.r)
		bminY = fmin2(bminY, s.cy-s.r)
		bmaxY = fmax2(bmaxY, s.cy+s.r)
		bminZ = fmin2(bminZ, s.cz-s.r)
		bmaxZ = fmax2(bmaxZ, s.cz+s.r)
		cminX = fmin2(cminX, s.cx)
		cmaxX = fmax2(cmaxX, s.cx)
		cminY = fmin2(cminY, s.cy)
		cmaxY = fmax2(cmaxY, s.cy)
		cminZ = fmin2(cminZ, s.cz)
		cmaxZ = fmax2(cmaxZ, s.cz)
	}

	nodes[ni].minX, nodes[ni].minY, nodes[ni].minZ = bminX, bminY, bminZ
	nodes[ni].maxX, nodes[ni].maxY, nodes[ni].maxZ = bmaxX, bmaxY, bmaxZ

	if count <= 4 {
		nodes[ni].left = -1
		nodes[ni].right = -1
		nodes[ni].start = start
		nodes[ni].count = count
		return ni
	}

	ex, ey, ez := cmaxX-cminX, cmaxY-cminY, cmaxZ-cminZ
	axis := 0
	split := 0.5 * (cminX + cmaxX)
	if ey > ex && ey >= ez {
		axis = 1
		split = 0.5 * (cminY + cmaxY)
	} else if ez > ex && ez > ey {
		axis = 2
		split = 0.5 * (cminZ + cmaxZ)
	}

	lo, hi := start, start+count-1
	for lo <= hi {
		s := spheres[idx[lo]]
		cval := s.cx
		if axis == 1 {
			cval = s.cy
		} else if axis == 2 {
			cval = s.cz
		}
		if cval < split {
			lo++
		} else {
			idx[lo], idx[hi] = idx[hi], idx[lo]
			hi--
		}
	}

	leftCnt := lo - start
	if leftCnt == 0 || leftCnt == count {
		leftCnt = count / 2
	}
	nodes[ni].left = buildBVH(spheres, idx, nodes, nextNode, start, leftCnt)
	nodes[ni].right = buildBVH(spheres, idx, nodes, nextNode, start+leftCnt, count-leftCnt)
	nodes[ni].start = 0
	nodes[ni].count = 0
	return ni
}

func hitAABB(n *BVHNode, r *Ray, tMax float64) bool {
	tx1 := (n.minX - r.ox) * r.ix
	tx2 := (n.maxX - r.ox) * r.ix
	tmin := fmin2(tx1, tx2)
	tmax := fmax2(tx1, tx2)

	ty1 := (n.minY - r.oy) * r.iy
	ty2 := (n.maxY - r.oy) * r.iy
	tmin = fmax2(tmin, fmin2(ty1, ty2))
	tmax = fmin2(tmax, fmax2(ty1, ty2))

	tz1 := (n.minZ - r.oz) * r.iz
	tz2 := (n.maxZ - r.oz) * r.iz
	tmin = fmax2(tmin, fmin2(tz1, tz2))
	tmax = fmin2(tmax, fmax2(tz1, tz2))

	return tmax >= fmax2(tmin, 1.0e-5) && tmin < tMax
}

func intersectBVH(spheres []Sphere, idx []int32, nodes []BVHNode, r *Ray, outHit *Hit) bool {
	var stack [32]int32
	sp := 1
	stack[0] = 0

	bestT := 1.0e30
	bestObj := int32(-1)

	for sp > 0 {
		sp--
		ni := stack[sp]
		node := &nodes[ni]
		if !hitAABB(node, r, bestT) {
			continue
		}
		if node.count > 0 {
			st := node.start
			en := st + node.count
			for k := st; k < en; k++ {
				si := idx[k]
				s := spheres[si]
				ocx := r.ox - s.cx
				ocy := r.oy - s.cy
				ocz := r.oz - s.cz
				b := ocx*r.dx + ocy*r.dy + ocz*r.dz
				c := ocx*ocx + ocy*ocy + ocz*ocz - s.r*s.r
				disc := b*b - c
				if disc > 0.0 {
					t := -b - math.Sqrt(disc)
					if t > 1.0e-5 && t < bestT {
						bestT = t
						bestObj = si
					}
				}
			}
		} else {
			stack[sp] = node.right
			sp++
			stack[sp] = node.left
			sp++
		}
	}

	if bestObj < 0 {
		return false
	}
	s := spheres[bestObj]
	invR := 1.0 / s.r
	outHit.t = bestT
	outHit.obj = bestObj
	outHit.nx = (r.ox + r.dx*bestT - s.cx) * invR
	outHit.ny = (r.oy + r.dy*bestT - s.cy) * invR
	outHit.nz = (r.oz + r.dz*bestT - s.cz) * invR
	return true
}

func traceRay(spheres []Sphere, idx []int32, nodes []BVHNode, ray Ray) Vec3 {
	light := Vec3{3.0 / 7.0, 6.0 / 7.0, 2.0 / 7.0}
	accum := Vec3{0, 0, 0}
	atten := Vec3{1, 1, 1}

	for depth := 0; depth < 4; depth++ {
		var h Hit
		if !intersectBVH(spheres, idx, nodes, &ray, &h) {
			skyT := 0.5 * (ray.dy + 1.0)
			sr := (1.0-skyT)*1.0 + skyT*0.45
			sg := (1.0-skyT)*1.0 + skyT*0.68
			sb := (1.0-skyT)*1.0 + skyT*1.0
			accum.x += atten.x * sr
			accum.y += atten.y * sg
			accum.z += atten.z * sb
			break
		}

		s := spheres[h.obj]
		hx := ray.ox + ray.dx*h.t
		hy := ray.oy + ray.dy*h.t
		hz := ray.oz + ray.dz*h.t
		pOff := Vec3{hx + h.nx*1.0e-4, hy + h.ny*1.0e-4, hz + h.nz*1.0e-4}

		if s.mat == 1 {
			ndotd := ray.dx*h.nx + ray.dy*h.ny + ray.dz*h.nz
			refl := Vec3{
				ray.dx - 2.0*ndotd*h.nx,
				ray.dy - 2.0*ndotd*h.ny,
				ray.dz - 2.0*ndotd*h.nz,
			}
			atten.x *= s.ar
			atten.y *= s.ag
			atten.z *= s.ab
			ray = makeRay(pOff, refl)
		} else {
			ndotl := h.nx*light.x + h.ny*light.y + h.nz*light.z
			if ndotl < 0.0 {
				ndotl = 0.0
			}
			shadow := 1.0
			if ndotl > 0.0 {
				sray := makeRay(pOff, light)
				var sh Hit
				if intersectBVH(spheres, idx, nodes, &sray, &sh) {
					shadow = 0.2
				}
			}
			wave := 0.85 + 0.15*math.Sin(hx*1.7)*math.Cos(hz*1.7)
			shade := (0.15 + 0.85*ndotl*shadow) * wave
			accum.x += atten.x * s.ar * shade
			accum.y += atten.y * s.ag * shade
			accum.z += atten.z * s.ab * shade
			break
		}
	}
	return accum
}

//go:noinline
func renderScene(spheres []Sphere, idx []int32, nodes []BVHNode, w, h int) float64 {
	cam := Vec3{0.0, 4.5, -16.5}
	invW := 1.0 / float64(w)
	invH := 1.0 / float64(h)
	aspect := float64(w) / float64(h)
	totalLum := 0.0

	for py := 0; py < h; py++ {
		v := 1.0 - 2.0*((float64(py)+0.5)*invH)
		for px := 0; px < w; px++ {
			u := (2.0*((float64(px)+0.5)*invW) - 1.0) * aspect
			dir := Vec3{u, v - 0.18, 1.6}
			ray := makeRay(cam, dir)
			col := traceRay(spheres, idx, nodes, ray)
			totalLum += 0.299*col.x + 0.587*col.y + 0.114*col.z
		}
	}
	return totalLum
}

func main() {
	const nSpheres = 256
	spheres := make([]Sphere, nSpheres)
	idx := make([]int32, nSpheres)
	nodes := make([]BVHNode, 2*nSpheres+4)

	spheres[0] = Sphere{0.0, -500.0, 0.0, 500.0, 0.65, 0.68, 0.72, 0}
	idx[0] = 0
	for i := 1; i < nSpheres; i++ {
		fi := float64(i)
		ang := fi * 0.47
		ring := 2.0 + fi*0.045
		cx := math.Cos(ang) * ring
		cz := math.Sin(ang) * ring
		cy := 0.55 + 1.8*math.Abs(math.Sin(fi*0.23))
		rad := 0.35 + 0.18*float64(i&3)
		mat := int64(0)
		if i%5 == 0 {
			mat = 1
		}
		spheres[i] = Sphere{
			cx, cy, cz, rad,
			0.35 + 0.60*float64(i%7)/6.0,
			0.30 + 0.65*float64(i%11)/10.0,
			0.35 + 0.60*float64(i%13)/12.0,
			mat,
		}
		idx[i] = int32(i)
	}

	t0 := time.Now()
	var nextNode int32
	buildBVH(spheres, idx, nodes, &nextNode, 0, nSpheres)
	lum := renderScene(spheres, idx, nodes, 640, 480)
	dtMs := float64(time.Since(t0).Nanoseconds()) / 1e6

	chk := int64(lum * 1000.0)
	fmt.Printf("time_ms=%.3f checksum=%d\n", dtMs, chk)
}
