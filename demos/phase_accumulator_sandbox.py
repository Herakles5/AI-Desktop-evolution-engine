#!/usr/bin/env python3
"""Sandbox: 32-bit vs 64-bit phase accumulator for sine generation (empirical check)."""
import math, time, struct

def gen32(n, freq, sr):
    phase=0.0
    inc=float(freq)/sr
    out=0.0
    t0=time.perf_counter()
    for _ in range(n):
        out+=math.sin(2*math.pi*phase)
        phase+=inc
        phase -= math.floor(phase)
    return time.perf_counter()-t0, out

def gen64(n, freq, sr):
    # 64-bit integer phase accumulator
    maxp=(1<<64)
    inc=int((freq/sr)*maxp) & (maxp-1)
    phase=0
    out=0.0
    t0=time.perf_counter()
    for _ in range(n):
        # map to float angle
        angle = (phase / maxp) * 2*math.pi
        out+=math.sin(angle)
        phase=(phase+inc) & (maxp-1)
    return time.perf_counter()-t0, out

if __name__=='__main__':
    N=200000; freq=440.123; sr=48000
    t32,s32=gen32(N,freq,sr)
    t64,s64=gen64(N,freq,sr)
    print({'N':N,'t32_s':round(t32,4),'t64_s':round(t64,4),'delta':abs(s32-s64),'ratio64_32':round(t64/max(t32,1e-9),3)})
