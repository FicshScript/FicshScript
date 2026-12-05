// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>

#define NB_PI 3.141592653589793
#define NB_SOLAR_MASS (4.0 * NB_PI * NB_PI)
#define NB_DAYS_PER_YEAR 365.24

typedef struct {
    double x, y, z, vx, vy, vz, mass;
} Body;

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static void init_bodies(Body *b) {
    b[0] = (Body){0.0, 0.0, 0.0, 0.0, 0.0, 0.0, NB_SOLAR_MASS};
    b[1] = (Body){
        4.84143144246472090e+00, -1.16032004402742839e+00, -1.03622044471123109e-01,
        1.66007664274403694e-03 * NB_DAYS_PER_YEAR,
        7.69901118419740425e-03 * NB_DAYS_PER_YEAR,
        -6.90460016972063023e-05 * NB_DAYS_PER_YEAR,
        9.54791938424326609e-04 * NB_SOLAR_MASS
    };
    b[2] = (Body){
        8.34336671824457987e+00, 4.12479856412430479e+00, -4.03523417114321381e-01,
        -2.76742510726862411e-03 * NB_DAYS_PER_YEAR,
        4.99852801234917238e-03 * NB_DAYS_PER_YEAR,
        2.30417297573763929e-05 * NB_DAYS_PER_YEAR,
        2.85885980666130812e-04 * NB_SOLAR_MASS
    };
    b[3] = (Body){
        1.28943695621391310e+01, -1.51111514016986312e+01, -2.23307578892655734e-01,
        2.96460137564761618e-03 * NB_DAYS_PER_YEAR,
        2.37847173959480950e-03 * NB_DAYS_PER_YEAR,
        -2.96589568540237556e-05 * NB_DAYS_PER_YEAR,
        4.36624404335156298e-05 * NB_SOLAR_MASS
    };
    b[4] = (Body){
        1.53796971148509165e+01, -2.59193146099879641e+01, 1.79258772950371181e-01,
        2.68067772490389322e-03 * NB_DAYS_PER_YEAR,
        1.62824170038242295e-03 * NB_DAYS_PER_YEAR,
        -9.51592254519715870e-05 * NB_DAYS_PER_YEAR,
        5.15138902046611451e-05 * NB_SOLAR_MASS
    };
    double px = 0.0, py = 0.0, pz = 0.0;
    for (int i = 0; i < 5; i++) {
        px += b[i].vx * b[i].mass;
        py += b[i].vy * b[i].mass;
        pz += b[i].vz * b[i].mass;
    }
    b[0].vx = -px / NB_SOLAR_MASS;
    b[0].vy = -py / NB_SOLAR_MASS;
    b[0].vz = -pz / NB_SOLAR_MASS;
}

__attribute__((noinline))
static void advance_nbody(Body *b, int64_t steps, double dt) {
    for (int64_t s = 0; s < steps; s++) {
        for (int i = 0; i < 5; i++) {
            for (int j = i + 1; j < 5; j++) {
                double dx = b[i].x - b[j].x;
                double dy = b[i].y - b[j].y;
                double dz = b[i].z - b[j].z;
                double d2 = dx * dx + dy * dy + dz * dz;
                double dist = sqrt(d2);
                double mag = dt / (d2 * dist);
                double mi = b[i].mass * mag;
                double mj = b[j].mass * mag;
                b[i].vx -= dx * mj;
                b[i].vy -= dy * mj;
                b[i].vz -= dz * mj;
                b[j].vx += dx * mi;
                b[j].vy += dy * mi;
                b[j].vz += dz * mi;
            }
        }
        for (int k = 0; k < 5; k++) {
            b[k].x += dt * b[k].vx;
            b[k].y += dt * b[k].vy;
            b[k].z += dt * b[k].vz;
        }
    }
}

static double energy(const Body *b) {
    double e = 0.0;
    for (int i = 0; i < 5; i++) {
        e += 0.5 * b[i].mass * (b[i].vx * b[i].vx + b[i].vy * b[i].vy + b[i].vz * b[i].vz);
        for (int j = i + 1; j < 5; j++) {
            double dx = b[i].x - b[j].x;
            double dy = b[i].y - b[j].y;
            double dz = b[i].z - b[j].z;
            double dist = sqrt(dx * dx + dy * dy + dz * dz);
            e -= (b[i].mass * b[j].mass) / dist;
        }
    }
    return e;
}

int main(void) {
    Body bodies[5];
    init_bodies(bodies);
    int64_t t0 = now_ns();
    advance_nbody(bodies, 2000000, 0.01);
    int64_t dt_ns = now_ns() - t0;
    double e = energy(bodies);
    int64_t chk_i = (int64_t)(e * 100000000.0);
    printf("time_ms=%.3f checksum=%lld\n", (double)dt_ns / 1e6, (long long)chk_i);
    return 0;
}
