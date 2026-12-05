// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

module main

import math
import time

struct Vec3 {
mut:
	x f64
	y f64
	z f64
}

struct Ray {
	ox f64
	oy f64
	oz f64
	dx f64
	dy f64
	dz f64
	ix f64
	iy f64
	iz f64
}

struct Sphere {
	cx  f64
	cy  f64
	cz  f64
	r   f64
	ar  f64
	ag  f64
	ab  f64
	mat i64
}

struct BVHNode {
mut:
	min_x f64
	min_y f64
	min_z f64
	max_x f64
	max_y f64
	max_z f64
	left  i32
	right i32
	start i32
	count i32
}

struct Hit {
mut:
	t   f64
	obj i32
	nx  f64
	ny  f64
	nz  f64
}

@[inline]
fn fmin2(a f64, b f64) f64 {
	return if a < b { a } else { b }
}

@[inline]
fn fmax2(a f64, b f64) f64 {
	return if a > b { a } else { b }
}

@[inline]
fn v3_norm(a Vec3) Vec3 {
	inv := 1.0 / math.sqrt(a.x * a.x + a.y * a.y + a.z * a.z)
	return Vec3{a.x * inv, a.y * inv, a.z * inv}
}

@[inline]
fn make_ray(o Vec3, d_in Vec3) Ray {
	d := v3_norm(d_in)
	ix := if math.abs(d.x) > 1.0e-12 { 1.0 / d.x } else { 1.0e30 }
	iy := if math.abs(d.y) > 1.0e-12 { 1.0 / d.y } else { 1.0e30 }
	iz := if math.abs(d.z) > 1.0e-12 { 1.0 / d.z } else { 1.0e30 }
	return Ray{o.x, o.y, o.z, d.x, d.y, d.z, ix, iy, iz}
}

fn build_bvh(spheres []Sphere, mut idx []i32, mut nodes []BVHNode, mut next_node []i32, start i32, count i32) i32 {
	ni := next_node[0]
	next_node[0] = ni + 1

	mut bmin_x := 1.0e30
	mut bmin_y := 1.0e30
	mut bmin_z := 1.0e30
	mut bmax_x := -1.0e30
	mut bmax_y := -1.0e30
	mut bmax_z := -1.0e30
	mut cmin_x := 1.0e30
	mut cmin_y := 1.0e30
	mut cmin_z := 1.0e30
	mut cmax_x := -1.0e30
	mut cmax_y := -1.0e30
	mut cmax_z := -1.0e30

	for k in 0 .. int(count) {
		s := spheres[idx[int(start) + k]]
		bmin_x = fmin2(bmin_x, s.cx - s.r)
		bmax_x = fmax2(bmax_x, s.cx + s.r)
		bmin_y = fmin2(bmin_y, s.cy - s.r)
		bmax_y = fmax2(bmax_y, s.cy + s.r)
		bmin_z = fmin2(bmin_z, s.cz - s.r)
		bmax_z = fmax2(bmax_z, s.cz + s.r)
		cmin_x = fmin2(cmin_x, s.cx)
		cmax_x = fmax2(cmax_x, s.cx)
		cmin_y = fmin2(cmin_y, s.cy)
		cmax_y = fmax2(cmax_y, s.cy)
		cmin_z = fmin2(cmin_z, s.cz)
		cmax_z = fmax2(cmax_z, s.cz)
	}

	nodes[ni].min_x = bmin_x
	nodes[ni].min_y = bmin_y
	nodes[ni].min_z = bmin_z
	nodes[ni].max_x = bmax_x
	nodes[ni].max_y = bmax_y
	nodes[ni].max_z = bmax_z

	if count <= 4 {
		nodes[ni].left = -1
		nodes[ni].right = -1
		nodes[ni].start = start
		nodes[ni].count = count
		return ni
	}

	ex := cmax_x - cmin_x
	ey := cmax_y - cmin_y
	ez := cmax_z - cmin_z
	mut axis := 0
	mut split := 0.5 * (cmin_x + cmax_x)
	if ey > ex && ey >= ez {
		axis = 1
		split = 0.5 * (cmin_y + cmax_y)
	} else if ez > ex && ez > ey {
		axis = 2
		split = 0.5 * (cmin_z + cmax_z)
	}

	mut lo := start
	mut hi := start + count - 1
	for lo <= hi {
		s := spheres[idx[lo]]
		cval := if axis == 0 { s.cx } else if axis == 1 { s.cy } else { s.cz }
		if cval < split {
			lo++
		} else {
			tmp := idx[lo]
			idx[lo] = idx[hi]
			idx[hi] = tmp
			hi--
		}
	}

	mut left_cnt := lo - start
	if left_cnt == 0 || left_cnt == count {
		left_cnt = count / 2
	}
	l_idx := build_bvh(spheres, mut idx, mut nodes, mut next_node, start, left_cnt)
	r_idx := build_bvh(spheres, mut idx, mut nodes, mut next_node, start + left_cnt, count - left_cnt)
	nodes[ni].left = l_idx
	nodes[ni].right = r_idx
	nodes[ni].start = 0
	nodes[ni].count = 0
	return ni
}

@[inline]
fn hit_aabb(n BVHNode, r Ray, t_max f64) bool {
	tx1 := (n.min_x - r.ox) * r.ix
	tx2 := (n.max_x - r.ox) * r.ix
	mut tmin := fmin2(tx1, tx2)
	mut tmax := fmax2(tx1, tx2)

	ty1 := (n.min_y - r.oy) * r.iy
	ty2 := (n.max_y - r.oy) * r.iy
	tmin = fmax2(tmin, fmin2(ty1, ty2))
	tmax = fmin2(tmax, fmax2(ty1, ty2))

	tz1 := (n.min_z - r.oz) * r.iz
	tz2 := (n.max_z - r.oz) * r.iz
	tmin = fmax2(tmin, fmin2(tz1, tz2))
	tmax = fmin2(tmax, fmax2(tz1, tz2))

	return tmax >= fmax2(tmin, 1.0e-5) && tmin < t_max
}

fn intersect_bvh(spheres []Sphere, idx []i32, nodes []BVHNode, r Ray, mut out_hit Hit) bool {
	mut stack := [32]i32{}
	mut sp := 1
	stack[0] = 0

	mut best_t := 1.0e30
	mut best_obj := i32(-1)

	for sp > 0 {
		sp--
		ni := stack[sp]
		node := nodes[ni]
		if !hit_aabb(node, r, best_t) {
			continue
		}
		if node.count > 0 {
			st := int(node.start)
			en := st + int(node.count)
			for k in st .. en {
				si := idx[k]
				s := spheres[si]
				ocx := r.ox - s.cx
				ocy := r.oy - s.cy
				ocz := r.oz - s.cz
				b := ocx * r.dx + ocy * r.dy + ocz * r.dz
				c := ocx * ocx + ocy * ocy + ocz * ocz - s.r * s.r
				disc := b * b - c
				if disc > 0.0 {
					t := -b - math.sqrt(disc)
					if t > 1.0e-5 && t < best_t {
						best_t = t
						best_obj = si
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

	if best_obj < 0 {
		return false
	}
	s := spheres[best_obj]
	inv_r := 1.0 / s.r
	out_hit.t = best_t
	out_hit.obj = best_obj
	out_hit.nx = (r.ox + r.dx * best_t - s.cx) * inv_r
	out_hit.ny = (r.oy + r.dy * best_t - s.cy) * inv_r
	out_hit.nz = (r.oz + r.dz * best_t - s.cz) * inv_r
	return true
}

fn trace_ray(spheres []Sphere, idx []i32, nodes []BVHNode, ray_in Ray) Vec3 {
	light := Vec3{3.0 / 7.0, 6.0 / 7.0, 2.0 / 7.0}
	mut ray := ray_in
	mut accum := Vec3{0.0, 0.0, 0.0}
	mut atten := Vec3{1.0, 1.0, 1.0}

	for _ in 0 .. 4 {
		mut h := Hit{}
		if !intersect_bvh(spheres, idx, nodes, ray, mut h) {
			sky_t := 0.5 * (ray.dy + 1.0)
			sr := (1.0 - sky_t) * 1.0 + sky_t * 0.45
			sg := (1.0 - sky_t) * 1.0 + sky_t * 0.68
			sb := (1.0 - sky_t) * 1.0 + sky_t * 1.0
			accum.x += atten.x * sr
			accum.y += atten.y * sg
			accum.z += atten.z * sb
			break
		}

		s := spheres[h.obj]
		hx := ray.ox + ray.dx * h.t
		hy := ray.oy + ray.dy * h.t
		hz := ray.oz + ray.dz * h.t
		p_off := Vec3{hx + h.nx * 1.0e-4, hy + h.ny * 1.0e-4, hz + h.nz * 1.0e-4}

		if s.mat == 1 {
			ndotd := ray.dx * h.nx + ray.dy * h.ny + ray.dz * h.nz
			refl := Vec3{
				ray.dx - 2.0 * ndotd * h.nx,
				ray.dy - 2.0 * ndotd * h.ny,
				ray.dz - 2.0 * ndotd * h.nz,
			}
			atten.x *= s.ar
			atten.y *= s.ag
			atten.z *= s.ab
			ray = make_ray(p_off, refl)
		} else {
			mut ndotl := h.nx * light.x + h.ny * light.y + h.nz * light.z
			if ndotl < 0.0 {
				ndotl = 0.0
			}
			mut shadow := 1.0
			if ndotl > 0.0 {
				sray := make_ray(p_off, light)
				mut sh := Hit{}
				if intersect_bvh(spheres, idx, nodes, sray, mut sh) {
					shadow = 0.2
				}
			}
			wave := 0.85 + 0.15 * math.sin(hx * 1.7) * math.cos(hz * 1.7)
			shade := (0.15 + 0.85 * ndotl * shadow) * wave
			accum.x += atten.x * s.ar * shade
			accum.y += atten.y * s.ag * shade
			accum.z += atten.z * s.ab * shade
			break
		}
	}
	return accum
}

@[noinline]
fn render_scene(spheres []Sphere, idx []i32, nodes []BVHNode, w int, h int) f64 {
	cam := Vec3{0.0, 4.5, -16.5}
	inv_w := 1.0 / f64(w)
	inv_h := 1.0 / f64(h)
	aspect := f64(w) / f64(h)
	mut total_lum := 0.0

	for py in 0 .. h {
		v := 1.0 - 2.0 * ((f64(py) + 0.5) * inv_h)
		for px in 0 .. w {
			u := (2.0 * ((f64(px) + 0.5) * inv_w) - 1.0) * aspect
			dir := Vec3{u, v - 0.18, 1.6}
			ray := make_ray(cam, dir)
			col := trace_ray(spheres, idx, nodes, ray)
			total_lum += 0.299 * col.x + 0.587 * col.y + 0.114 * col.z
		}
	}
	return total_lum
}

fn main() {
	n_spheres := 256
	mut spheres := []Sphere{len: n_spheres}
	mut idx := []i32{len: n_spheres}
	mut nodes := []BVHNode{len: 2 * n_spheres + 4}

	spheres[0] = Sphere{0.0, -500.0, 0.0, 500.0, 0.65, 0.68, 0.72, 0}
	idx[0] = 0
	for i in 1 .. n_spheres {
		fi := f64(i)
		ang := fi * 0.47
		ring := 2.0 + fi * 0.045
		cx := math.cos(ang) * ring
		cz := math.sin(ang) * ring
		cy := 0.55 + 1.8 * math.abs(math.sin(fi * 0.23))
		rad := 0.35 + 0.18 * f64(i & 3)
		mat := if (i % 5) == 0 { i64(1) } else { i64(0) }
		spheres[i] = Sphere{
			cx, cy, cz, rad,
			0.35 + 0.60 * f64(i % 7) / 6.0,
			0.30 + 0.65 * f64(i % 11) / 10.0,
			0.35 + 0.60 * f64(i % 13) / 12.0,
			mat,
		}
		idx[i] = i32(i)
	}

	sw := time.new_stopwatch()
	mut next_node := [i32(0)]
	build_bvh(spheres, mut idx, mut nodes, mut next_node, 0, i32(n_spheres))
	lum := render_scene(spheres, idx, nodes, 640, 480)
	ms := f64(sw.elapsed().nanoseconds()) / 1e6

	chk := i64(lum * 1000.0)
	println('time_ms=${ms:.3f} checksum=${chk}')
}
