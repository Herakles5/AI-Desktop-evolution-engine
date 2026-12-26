#!/usr/bin/env python3
"""Sandbox demo: synthetic RGB+Depth+LiDAR fusion benchmark (measurable)."""
import json, time, random, statistics

def fuse(rgb, depth, lidar):
    # lightweight fusion proxy: normalize + weighted sum
    n = min(len(rgb), len(depth), len(lidar))
    out=[]
    for i in range(n):
        out.append(0.5*rgb[i] + 0.3*depth[i] + 0.2*lidar[i])
    return out

def main():
    random.seed(42)
    n=256
    lat=[]
    errors=[]
    for _ in range(200):
        rgb=[random.random() for _ in range(n)]
        depth=[random.random() for _ in range(n)]
        lidar=[random.random() for _ in range(n)]
        t0=time.perf_counter()
        out=fuse(rgb,depth,lidar)
        lat.append((time.perf_counter()-t0)*1000)
        # measurable criterion: output stays in expected range
        errors.append(0 if all(0<=v<=1.000001 for v in out) else 1)
    result={
        'ok': sum(errors)==0,
        'samples': 200,
        'fusion_dim': n,
        'latency_ms_avg': round(statistics.mean(lat),4),
        'latency_ms_p95': round(sorted(lat)[int(len(lat)*0.95)-1],4),
        'range_errors': sum(errors),
        'criterion': 'range_errors==0 and latency_ms_p95 < 5.0'
    }
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result['ok'] and result['latency_ms_p95'] < 5.0 else 1)

if __name__=='__main__':
    main()
