// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

use std::time::Instant;

#[derive(Clone, Copy)]
struct Vec3 {
    x: f64,
    y: f64,
    z: f64,
}

#[derive(Clone, Copy)]
struct Ray {
    ox: f64,
    oy: f64,
    oz: f64,
    dx: f64,
    dy: f64,
    dz: f64,
    ix: f64,
    iy: f64,
    iz: f64,
}

#[derive(Clone, Copy)]
struct Sphere {
    cx: f64,
    cy: f64,
    cz: f64,
    r: f64,
    ar: f64,
    ag: f64,
    ab: f64,
    mat: i64,
}

#[derive(Clone, Copy, Default)]
struct BVHNode {
    min_x: f64,
    min_y: f64,
    min_z: f64,
    max_x: f64,
    max_y: f64,
    max_z: f64,
    left: i32,
    right: i32,
    start: i32,
    count: i32,
}

#[derive(Clone, Copy)]
struct Hit {
    t: f64,
    obj: i32,
    nx: f64,
    ny: f64,
    nz: f64,
}

#[inline(always)]
fn fmin2(a: f64, b: f64) -> f64 {
    if a < b { a } else { b }
}

#[inline(always)]
fn fmax2(a: f64, b: f64) -> f64 {
    if a > b { a } else { b }
}

#[inline(always)]
fn v3_norm(a: Vec3) -> Vec3 {
    let inv = 1.0 / (a.x * a.x + a.y * a.y + a.z * a.z).sqrt();
    Vec3 { x: a.x * inv, y: a.y * inv, z: a.z * inv }
}

#[inline(always)]
fn make_ray(o: Vec3, d_in: Vec3) -> Ray {
    let d = v3_norm(d_in);
    let ix = if d.x.abs() > 1.0e-12 { 1.0 / d.x } else { 1.0e30 };
    let iy = if d.y.abs() > 1.0e-12 { 1.0 / d.y } else { 1.0e30 };
    let iz = if d.z.abs() > 1.0e-12 { 1.0 / d.z } else { 1.0e30 };
    Ray { ox: o.x, oy: o.y, oz: o.z, dx: d.x, dy: d.y, dz: d.z, ix, iy, iz }
}

fn build_bvh(
    spheres: &[Sphere],
    idx: &mut [i32],
    nodes: &mut [BVHNode],
    next_node: &mut i32,
    start: i32,
    count: i32,
) -> i32 {
    let ni = *next_node;
    *next_node += 1;

    let (mut bmin_x, mut bmin_y, mut bmin_z) = (1.0e30, 1.0e30, 1.0e30);
    let (mut bmax_x, mut bmax_y, mut bmax_z) = (-1.0e30, -1.0e30, -1.0e30);
    let (mut cmin_x, mut cmin_y, mut cmin_z) = (1.0e30, 1.0e30, 1.0e30);
    let (mut cmax_x, mut cmax_y, mut cmax_z) = (-1.0e30, -1.0e30, -1.0e30);

    for k in 0..count {
        let s = spheres[idx[(start + k) as usize] as usize];
        bmin_x = fmin2(bmin_x, s.cx - s.r); bmax_x = fmax2(bmax_x, s.cx + s.r);
        bmin_y = fmin2(bmin_y, s.cy - s.r); bmax_y = fmax2(bmax_y, s.cy + s.r);
        bmin_z = fmin2(bmin_z, s.cz - s.r); bmax_z = fmax2(bmax_z, s.cz + s.r);
        cmin_x = fmin2(cmin_x, s.cx); cmax_x = fmax2(cmax_x, s.cx);
        cmin_y = fmin2(cmin_y, s.cy); cmax_y = fmax2(cmax_y, s.cy);
        cmin_z = fmin2(cmin_z, s.cz); cmax_z = fmax2(cmax_z, s.cz);
    }

    let n = &mut nodes[ni as usize];
    n.min_x = bmin_x; n.min_y = bmin_y; n.min_z = bmin_z;
    n.max_x = bmax_x; n.max_y = bmax_y; n.max_z = bmax_z;

    if count <= 4 {
        n.left = -1; n.right = -1;
        n.start = start; n.count = count;
        return ni;
    }

    let (ex, ey, ez) = (cmax_x - cmin_x, cmax_y - cmin_y, cmax_z - cmin_z);
    let (axis, split) = if ey > ex && ey >= ez {
        (1, 0.5 * (cmin_y + cmax_y))
    } else if ez > ex && ez > ey {
        (2, 0.5 * (cmin_z + cmax_z))
    } else {
        (0, 0.5 * (cmin_x + cmax_x))
    };

    let mut lo = start;
    let mut hi = start + count - 1;
    while lo <= hi {
        let s = spheres[idx[lo as usize] as usize];
        let cval = match axis { 0 => s.cx, 1 => s.cy, _ => s.cz };
        if cval < split {
            lo += 1;
        } else {
            idx.swap(lo as usize, hi as usize);
            hi -= 1;
        }
    }

    let mut left_cnt = lo - start;
    if left_cnt == 0 || left_cnt == count {
        left_cnt = count / 2;
    }
    let l_idx = build_bvh(spheres, idx, nodes, next_node, start, left_cnt);
    let r_idx = build_bvh(spheres, idx, nodes, next_node, start + left_cnt, count - left_cnt);
    let n2 = &mut nodes[ni as usize];
    n2.left = l_idx;
    n2.right = r_idx;
    n2.start = 0;
    n2.count = 0;
    ni
}

#[inline(always)]
fn hit_aabb(n: &BVHNode, r: &Ray, t_max: f64) -> bool {
    let tx1 = (n.min_x - r.ox) * r.ix;
    let tx2 = (n.max_x - r.ox) * r.ix;
    let mut tmin = fmin2(tx1, tx2);
    let mut tmax = fmax2(tx1, tx2);

    let ty1 = (n.min_y - r.oy) * r.iy;
    let ty2 = (n.max_y - r.oy) * r.iy;
    tmin = fmax2(tmin, fmin2(ty1, ty2));
    tmax = fmin2(tmax, fmax2(ty1, ty2));

    let tz1 = (n.min_z - r.oz) * r.iz;
    let tz2 = (n.max_z - r.oz) * r.iz;
    tmin = fmax2(tmin, fmin2(tz1, tz2));
    tmax = fmin2(tmax, fmax2(tz1, tz2));

    tmax >= fmax2(tmin, 1.0e-5) && tmin < t_max
}

fn intersect_bvh(spheres: &[Sphere], idx: &[i32], nodes: &[BVHNode], r: &Ray) -> Option<Hit> {
    let mut stack = [0i32; 32];
    let mut sp: usize = 1;
    stack[0] = 0;

    let mut best_t = 1.0e30;
    let mut best_obj: i32 = -1;

    while sp > 0 {
        sp -= 1;
        let ni = stack[sp] as usize;
        let node = &nodes[ni];
        if !hit_aabb(node, r, best_t) {
            continue;
        }
        if node.count > 0 {
            let st = node.start as usize;
            let en = st + node.count as usize;
            for k in st..en {
                let si = idx[k] as usize;
                let s = spheres[si];
                let ocx = r.ox - s.cx;
                let ocy = r.oy - s.cy;
                let ocz = r.oz - s.cz;
                let b = ocx * r.dx + ocy * r.dy + ocz * r.dz;
                let c = ocx * ocx + ocy * ocy + ocz * ocz - s.r * s.r;
                let disc = b * b - c;
                if disc > 0.0 {
                    let t = -b - disc.sqrt();
                    if t > 1.0e-5 && t < best_t {
                        best_t = t;
                        best_obj = si as i32;
                    }
                }
            }
        } else {
            stack[sp] = node.right;
            sp += 1;
            stack[sp] = node.left;
            sp += 1;
        }
    }

    if best_obj < 0 {
        return None;
    }
    let s = spheres[best_obj as usize];
    let inv_r = 1.0 / s.r;
    Some(Hit {
        t: best_t,
        obj: best_obj,
        nx: (r.ox + r.dx * best_t - s.cx) * inv_r,
        ny: (r.oy + r.dy * best_t - s.cy) * inv_r,
        nz: (r.oz + r.dz * best_t - s.cz) * inv_r,
    })
}

fn trace_ray(spheres: &[Sphere], idx: &[i32], nodes: &[BVHNode], mut ray: Ray) -> Vec3 {
    let light = Vec3 { x: 3.0 / 7.0, y: 6.0 / 7.0, z: 2.0 / 7.0 };
    let mut accum = Vec3 { x: 0.0, y: 0.0, z: 0.0 };
    let mut atten = Vec3 { x: 1.0, y: 1.0, z: 1.0 };

    for _ in 0..4 {
        let Some(h) = intersect_bvh(spheres, idx, nodes, &ray) else {
            let sky_t = 0.5 * (ray.dy + 1.0);
            let sr = (1.0 - sky_t) * 1.0 + sky_t * 0.45;
            let sg = (1.0 - sky_t) * 1.0 + sky_t * 0.68;
            let sb = (1.0 - sky_t) * 1.0 + sky_t * 1.0;
            accum.x += atten.x * sr;
            accum.y += atten.y * sg;
            accum.z += atten.z * sb;
            break;
        };

        let s = spheres[h.obj as usize];
        let hx = ray.ox + ray.dx * h.t;
        let hy = ray.oy + ray.dy * h.t;
        let hz = ray.oz + ray.dz * h.t;
        let p_off = Vec3 { x: hx + h.nx * 1.0e-4, y: hy + h.ny * 1.0e-4, z: hz + h.nz * 1.0e-4 };

        if s.mat == 1 {
            let ndotd = ray.dx * h.nx + ray.dy * h.ny + ray.dz * h.nz;
            let refl = Vec3 {
                x: ray.dx - 2.0 * ndotd * h.nx,
                y: ray.dy - 2.0 * ndotd * h.ny,
                z: ray.dz - 2.0 * ndotd * h.nz,
            };
            atten.x *= s.ar;
            atten.y *= s.ag;
            atten.z *= s.ab;
            ray = make_ray(p_off, refl);
        } else {
            let mut ndotl = h.nx * light.x + h.ny * light.y + h.nz * light.z;
            if ndotl < 0.0 { ndotl = 0.0; }
            let mut shadow = 1.0;
            if ndotl > 0.0 {
                let sray = make_ray(p_off, light);
                if intersect_bvh(spheres, idx, nodes, &sray).is_some() {
                    shadow = 0.2;
                }
            }
            let wave = 0.85 + 0.15 * (hx * 1.7).sin() * (hz * 1.7).cos();
            let shade = (0.15 + 0.85 * ndotl * shadow) * wave;
            accum.x += atten.x * s.ar * shade;
            accum.y += atten.y * s.ag * shade;
            accum.z += atten.z * s.ab * shade;
            break;
        }
    }
    accum
}

#[inline(never)]
fn render_scene(spheres: &[Sphere], idx: &[i32], nodes: &[BVHNode], w: usize, h: usize) -> f64 {
    let cam = Vec3 { x: 0.0, y: 4.5, z: -16.5 };
    let inv_w = 1.0 / (w as f64);
    let inv_h = 1.0 / (h as f64);
    let aspect = (w as f64) / (h as f64);
    let mut total_lum = 0.0;

    for py in 0..h {
        let v = 1.0 - 2.0 * (((py as f64) + 0.5) * inv_h);
        for px in 0..w {
            let u = (2.0 * (((px as f64) + 0.5) * inv_w) - 1.0) * aspect;
            let dir = Vec3 { x: u, y: v - 0.18, z: 1.6 };
            let ray = make_ray(cam, dir);
            let col = trace_ray(spheres, idx, nodes, ray);
            total_lum += 0.299 * col.x + 0.587 * col.y + 0.114 * col.z;
        }
    }
    total_lum
}

fn main() {
    let n_spheres: usize = 256;
    let mut spheres = Vec::with_capacity(n_spheres);
    let mut idx = vec![0i32; n_spheres];
    let mut nodes = vec![BVHNode::default(); 2 * n_spheres + 4];

    spheres.push(Sphere { cx: 0.0, cy: -500.0, cz: 0.0, r: 500.0, ar: 0.65, ag: 0.68, ab: 0.72, mat: 0 });
    idx[0] = 0;
    for i in 1..n_spheres {
        let fi = i as f64;
        let ang = fi * 0.47;
        let ring = 2.0 + fi * 0.045;
        let cx = ang.cos() * ring;
        let cz = ang.sin() * ring;
        let cy = 0.55 + 1.8 * (fi * 0.23).sin().abs();
        let rad = 0.35 + 0.18 * ((i & 3) as f64);
        let mat = if (i % 5) == 0 { 1 } else { 0 };
        spheres.push(Sphere {
            cx, cy, cz, r: rad,
            ar: 0.35 + 0.60 * ((i % 7) as f64) / 6.0,
            ag: 0.30 + 0.65 * ((i % 11) as f64) / 10.0,
            ab: 0.35 + 0.60 * ((i % 13) as f64) / 12.0,
            mat,
        });
        idx[i] = i as i32;
    }

    let t0 = Instant::now();
    let mut next_node: i32 = 0;
    build_bvh(&spheres, &mut idx, &mut nodes, &mut next_node, 0, n_spheres as i32);
    let lum = render_scene(&spheres, &idx, &nodes, 640, 480);
    let dt_ms = t0.elapsed().as_secs_f64() * 1000.0;

    let chk = (lum * 1000.0) as i64;
    println!("time_ms={:.3} checksum={}", dt_ms, chk);
}
