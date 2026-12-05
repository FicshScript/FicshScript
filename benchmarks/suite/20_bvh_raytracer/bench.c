// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

typedef struct { double x, y, z; } Vec3;
typedef struct { double ox, oy, oz, dx, dy, dz, ix, iy, iz; } Ray;
typedef struct { double cx, cy, cz, r, ar, ag, ab; int64_t mat; } Sphere;
typedef struct {
    double min_x, min_y, min_z, max_x, max_y, max_z;
    int32_t left, right, start, count;
} BVHNode;
typedef struct { double t; int32_t obj; double nx, ny, nz; } Hit;

static inline double fmin2(double a, double b) { return a < b ? a : b; }
static inline double fmax2(double a, double b) { return a > b ? a : b; }

static inline Vec3 v3_norm(Vec3 a) {
    double inv = 1.0 / sqrt(a.x * a.x + a.y * a.y + a.z * a.z);
    Vec3 r = { a.x * inv, a.y * inv, a.z * inv };
    return r;
}

static inline Ray make_ray(Vec3 o, Vec3 d_in) {
    Vec3 d = v3_norm(d_in);
    double ix = fabs(d.x) > 1.0e-12 ? (1.0 / d.x) : 1.0e30;
    double iy = fabs(d.y) > 1.0e-12 ? (1.0 / d.y) : 1.0e30;
    double iz = fabs(d.z) > 1.0e-12 ? (1.0 / d.z) : 1.0e30;
    Ray r = { o.x, o.y, o.z, d.x, d.y, d.z, ix, iy, iz };
    return r;
}

static int32_t build_bvh(const Sphere *spheres, int32_t *idx, BVHNode *nodes, int32_t *next_node, int32_t start, int32_t count) {
    int32_t ni = (*next_node)++;
    double bmin_x = 1.0e30, bmin_y = 1.0e30, bmin_z = 1.0e30;
    double bmax_x = -1.0e30, bmax_y = -1.0e30, bmax_z = -1.0e30;
    double cmin_x = 1.0e30, cmin_y = 1.0e30, cmin_z = 1.0e30;
    double cmax_x = -1.0e30, cmax_y = -1.0e30, cmax_z = -1.0e30;

    for (int32_t k = 0; k < count; k++) {
        Sphere s = spheres[idx[start + k]];
        bmin_x = fmin2(bmin_x, s.cx - s.r); bmax_x = fmax2(bmax_x, s.cx + s.r);
        bmin_y = fmin2(bmin_y, s.cy - s.r); bmax_y = fmax2(bmax_y, s.cy + s.r);
        bmin_z = fmin2(bmin_z, s.cz - s.r); bmax_z = fmax2(bmax_z, s.cz + s.r);
        cmin_x = fmin2(cmin_x, s.cx); cmax_x = fmax2(cmax_x, s.cx);
        cmin_y = fmin2(cmin_y, s.cy); cmax_y = fmax2(cmax_y, s.cy);
        cmin_z = fmin2(cmin_z, s.cz); cmax_z = fmax2(cmax_z, s.cz);
    }

    nodes[ni].min_x = bmin_x; nodes[ni].min_y = bmin_y; nodes[ni].min_z = bmin_z;
    nodes[ni].max_x = bmax_x; nodes[ni].max_y = bmax_y; nodes[ni].max_z = bmax_z;

    if (count <= 4) {
        nodes[ni].left = -1; nodes[ni].right = -1;
        nodes[ni].start = start; nodes[ni].count = count;
        return ni;
    }

    double ex = cmax_x - cmin_x, ey = cmax_y - cmin_y, ez = cmax_z - cmin_z;
    int axis = 0;
    double split = 0.5 * (cmin_x + cmax_x);
    if (ey > ex && ey >= ez) { axis = 1; split = 0.5 * (cmin_y + cmax_y); }
    else if (ez > ex && ez > ey) { axis = 2; split = 0.5 * (cmin_z + cmax_z); }

    int32_t lo = start, hi = start + count - 1;
    while (lo <= hi) {
        Sphere s = spheres[idx[lo]];
        double cval = (axis == 0) ? s.cx : (axis == 1 ? s.cy : s.cz);
        if (cval < split) {
            lo++;
        } else {
            int32_t tmp = idx[lo]; idx[lo] = idx[hi]; idx[hi] = tmp;
            hi--;
        }
    }

    int32_t left_cnt = lo - start;
    if (left_cnt == 0 || left_cnt == count) left_cnt = count / 2;
    nodes[ni].left = build_bvh(spheres, idx, nodes, next_node, start, left_cnt);
    nodes[ni].right = build_bvh(spheres, idx, nodes, next_node, start + left_cnt, count - left_cnt);
    nodes[ni].start = 0;
    nodes[ni].count = 0;
    return ni;
}

static inline int hit_aabb(const BVHNode *n, const Ray *r, double t_max) {
    double tx1 = (n->min_x - r->ox) * r->ix;
    double tx2 = (n->max_x - r->ox) * r->ix;
    double tmin = fmin2(tx1, tx2);
    double tmax = fmax2(tx1, tx2);

    double ty1 = (n->min_y - r->oy) * r->iy;
    double ty2 = (n->max_y - r->oy) * r->iy;
    tmin = fmax2(tmin, fmin2(ty1, ty2));
    tmax = fmin2(tmax, fmax2(ty1, ty2));

    double tz1 = (n->min_z - r->oz) * r->iz;
    double tz2 = (n->max_z - r->oz) * r->iz;
    tmin = fmax2(tmin, fmin2(tz1, tz2));
    tmax = fmin2(tmax, fmax2(tz1, tz2));

    return tmax >= fmax2(tmin, 1.0e-5) && tmin < t_max;
}

static int intersect_bvh(const Sphere *spheres, const int32_t *idx, const BVHNode *nodes, const Ray *r, Hit *out_hit) {
    int32_t stack[32];
    int sp = 0;
    stack[sp++] = 0;

    double best_t = 1.0e30;
    int32_t best_obj = -1;

    while (sp > 0) {
        int32_t ni = stack[--sp];
        if (!hit_aabb(&nodes[ni], r, best_t)) continue;
        int32_t cnt = nodes[ni].count;
        if (cnt > 0) {
            int32_t st = nodes[ni].start;
            for (int32_t k = st; k < st + cnt; k++) {
                int32_t si = idx[k];
                Sphere s = spheres[si];
                double ocx = r->ox - s.cx;
                double ocy = r->oy - s.cy;
                double ocz = r->oz - s.cz;
                double b = ocx * r->dx + ocy * r->dy + ocz * r->dz;
                double c = ocx * ocx + ocy * ocy + ocz * ocz - s.r * s.r;
                double disc = b * b - c;
                if (disc > 0.0) {
                    double t = -b - sqrt(disc);
                    if (t > 1.0e-5 && t < best_t) {
                        best_t = t;
                        best_obj = si;
                    }
                }
            }
        } else {
            stack[sp++] = nodes[ni].right;
            stack[sp++] = nodes[ni].left;
        }
    }

    if (best_obj < 0) return 0;
    Sphere s = spheres[best_obj];
    double inv_r = 1.0 / s.r;
    out_hit->t = best_t;
    out_hit->obj = best_obj;
    out_hit->nx = (r->ox + r->dx * best_t - s.cx) * inv_r;
    out_hit->ny = (r->oy + r->dy * best_t - s.cy) * inv_r;
    out_hit->nz = (r->oz + r->dz * best_t - s.cz) * inv_r;
    return 1;
}

static Vec3 trace_ray(const Sphere *spheres, const int32_t *idx, const BVHNode *nodes, Ray ray) {
    const Vec3 light = { 3.0 / 7.0, 6.0 / 7.0, 2.0 / 7.0 };
    Vec3 accum = { 0.0, 0.0, 0.0 };
    Vec3 atten = { 1.0, 1.0, 1.0 };

    for (int depth = 0; depth < 4; depth++) {
        Hit h;
        if (!intersect_bvh(spheres, idx, nodes, &ray, &h)) {
            double sky_t = 0.5 * (ray.dy + 1.0);
            double sr = (1.0 - sky_t) * 1.0 + sky_t * 0.45;
            double sg = (1.0 - sky_t) * 1.0 + sky_t * 0.68;
            double sb = (1.0 - sky_t) * 1.0 + sky_t * 1.0;
            accum.x += atten.x * sr;
            accum.y += atten.y * sg;
            accum.z += atten.z * sb;
            break;
        }

        Sphere s = spheres[h.obj];
        double hx = ray.ox + ray.dx * h.t;
        double hy = ray.oy + ray.dy * h.t;
        double hz = ray.oz + ray.dz * h.t;
        Vec3 p_off = { hx + h.nx * 1.0e-4, hy + h.ny * 1.0e-4, hz + h.nz * 1.0e-4 };

        if (s.mat == 1) {
            double ndotd = ray.dx * h.nx + ray.dy * h.ny + ray.dz * h.nz;
            Vec3 refl = {
                ray.dx - 2.0 * ndotd * h.nx,
                ray.dy - 2.0 * ndotd * h.ny,
                ray.dz - 2.0 * ndotd * h.nz,
            };
            atten.x *= s.ar; atten.y *= s.ag; atten.z *= s.ab;
            ray = make_ray(p_off, refl);
        } else {
            double ndotl = h.nx * light.x + h.ny * light.y + h.nz * light.z;
            if (ndotl < 0.0) ndotl = 0.0;
            double shadow = 1.0;
            if (ndotl > 0.0) {
                Ray sray = make_ray(p_off, light);
                Hit sh;
                if (intersect_bvh(spheres, idx, nodes, &sray, &sh)) shadow = 0.2;
            }
            double wave = 0.85 + 0.15 * sin(hx * 1.7) * cos(hz * 1.7);
            double shade = (0.15 + 0.85 * ndotl * shadow) * wave;
            accum.x += atten.x * s.ar * shade;
            accum.y += atten.y * s.ag * shade;
            accum.z += atten.z * s.ab * shade;
            break;
        }
    }
    return accum;
}

__attribute__((noinline))
static double render_scene(const Sphere *spheres, const int32_t *idx, const BVHNode *nodes, int64_t w, int64_t h) {
    Vec3 cam = { 0.0, 4.5, -16.5 };
    double inv_w = 1.0 / (double)w;
    double inv_h = 1.0 / (double)h;
    double aspect = (double)w / (double)h;
    double total_lum = 0.0;

    for (int64_t py = 0; py < h; py++) {
        double v = 1.0 - 2.0 * (((double)py + 0.5) * inv_h);
        for (int64_t px = 0; px < w; px++) {
            double u = (2.0 * (((double)px + 0.5) * inv_w) - 1.0) * aspect;
            Vec3 dir = { u, v - 0.18, 1.6 };
            Ray ray = make_ray(cam, dir);
            Vec3 col = trace_ray(spheres, idx, nodes, ray);
            total_lum += 0.299 * col.x + 0.587 * col.y + 0.114 * col.z;
        }
    }
    return total_lum;
}

int main(void) {
    const int64_t n_spheres = 256;
    Sphere *spheres = malloc((size_t)n_spheres * sizeof(Sphere));
    int32_t *idx = malloc((size_t)n_spheres * sizeof(int32_t));
    BVHNode *nodes = malloc((size_t)(2 * n_spheres + 4) * sizeof(BVHNode));
    if (!spheres || !idx || !nodes) return 1;

    spheres[0] = (Sphere){ 0.0, -500.0, 0.0, 500.0, 0.65, 0.68, 0.72, 0 };
    idx[0] = 0;
    for (int64_t i = 1; i < n_spheres; i++) {
        double fi = (double)i;
        double ang = fi * 0.47;
        double ring = 2.0 + fi * 0.045;
        double cx = cos(ang) * ring;
        double cz = sin(ang) * ring;
        double cy = 0.55 + 1.8 * fabs(sin(fi * 0.23));
        double rad = 0.35 + 0.18 * (double)(i & 3);
        int64_t mat = ((i % 5) == 0) ? 1 : 0;
        spheres[i] = (Sphere){
            cx, cy, cz, rad,
            0.35 + 0.60 * (double)(i % 7) / 6.0,
            0.30 + 0.65 * (double)(i % 11) / 10.0,
            0.35 + 0.60 * (double)(i % 13) / 12.0,
            mat,
        };
        idx[i] = (int32_t)i;
    }

    int64_t t0 = now_ns();
    int32_t next_node = 0;
    build_bvh(spheres, idx, nodes, &next_node, 0, (int32_t)n_spheres);
    double lum = render_scene(spheres, idx, nodes, 640, 480);
    int64_t dt_ns = now_ns() - t0;

    int64_t chk = (int64_t)(lum * 1000.0);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk);
    free(spheres);
    free(idx);
    free(nodes);
    return 0;
}
