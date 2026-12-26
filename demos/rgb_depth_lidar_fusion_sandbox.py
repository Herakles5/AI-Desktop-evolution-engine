#!/usr/bin/env python3
"""Proper sandbox demo: RGB+Depth+LiDAR fusion experiment with measurable criteria.

No real sensors here: uses deterministic synthetic multimodal samples.
Goal: test a lightweight fusion model against a baseline and report clear pass/fail.
"""
from __future__ import annotations
import json, math, random, statistics, time

CLASSES = ["clear", "obstacle", "person"]


def make_sample(label: int, noise: float = 0.05):
    # RGB embedding (8), depth embedding (4), lidar embedding (4)
    rgb = [0.0] * 8
    depth = [0.0] * 4
    lidar = [0.0] * 4
    # class signature
    for i in range(8): rgb[i] = (1.0 if i % 3 == label else 0.2)
    for i in range(4): depth[i] = (1.0 if i == label else 0.1)
    for i in range(4): lidar[i] = (1.0 if (i + label) % 3 == 0 else 0.15)
    # noise + modality dropout simulation handled by caller
    rgb = [v + random.uniform(-noise, noise) for v in rgb]
    depth = [v + random.uniform(-noise, noise) for v in depth]
    lidar = [v + random.uniform(-noise, noise) for v in lidar]
    return {"rgb": rgb, "depth": depth, "lidar": lidar, "label": label}


def make_dataset(n=300, noise=0.08, dropout_prob=0.15):
    data = []
    for _ in range(n):
        label = random.randrange(len(CLASSES))
        s = make_sample(label, noise=noise)
        # simulate sensor dropout
        if random.random() < dropout_prob: s["rgb"] = [0.0] * len(s["rgb"])
        if random.random() < dropout_prob: s["depth"] = [0.0] * len(s["depth"])
        if random.random() < dropout_prob: s["lidar"] = [0.0] * len(s["lidar"])
        data.append(s)
    return data


def softmax(xs):
    m = max(xs)
    ex = [math.exp(x - m) for x in xs]
    s = sum(ex)
    return [x / s for x in ex]


class LightweightFusionTransformer:
    """Tiny attention-style fusion over 3 modality tokens (deterministic prototype model)."""
    def __init__(self):
        # prototype signatures per class per modality
        self.proto = []
        for c in range(len(CLASSES)):
            s = make_sample(c, noise=0.0)
            self.proto.append(s)

    def score(self, vec, proto):
        # cosine-like dot score
        return sum(a*b for a,b in zip(vec,proto))

    def predict(self, s):
        # modality confidence = signal energy (drops out -> low confidence)
        e_rgb = sum(abs(x) for x in s['rgb']) + 1e-6
        e_depth = sum(abs(x) for x in s['depth']) + 1e-6
        e_lidar = sum(abs(x) for x in s['lidar']) + 1e-6
        att = softmax([e_rgb, e_depth, e_lidar])
        best_c, best = 0, -1e9
        for c,p in enumerate(self.proto):
            sc = att[0]*self.score(s['rgb'], p['rgb']) + att[1]*self.score(s['depth'], p['depth']) + att[2]*self.score(s['lidar'], p['lidar'])
            if sc > best:
                best, best_c = sc, c
        return best_c


def baseline_predict(s):
    # naive RGB-only argmax bucket
    v = sum(s["rgb"]) / max(1, len(s["rgb"]))
    if v > 0.45: return 0
    if v > 0.25: return 1
    return 2


def evaluate(model, data):
    correct = 0
    lat = []
    for s in data:
        t0 = time.perf_counter()
        pred = model.predict(s) if hasattr(model, "predict") else model(s)
        lat.append((time.perf_counter() - t0) * 1000)
        correct += int(pred == s["label"])
    return {
        "accuracy": correct / max(1, len(data)),
        "latency_ms_avg": statistics.mean(lat),
        "latency_ms_p95": sorted(lat)[int(len(lat) * 0.95) - 1],
    }


def main():
    random.seed(42)
    train = make_dataset(200, noise=0.05, dropout_prob=0.05)  # not used for training; deterministic model
    test = make_dataset(400, noise=0.10, dropout_prob=0.20)
    model = LightweightFusionTransformer()
    fused = evaluate(model, test)
    base = evaluate(baseline_predict, test)

    improvement = fused["accuracy"] - base["accuracy"]
    result = {
        "ok": bool(fused["accuracy"] >= 0.80 and improvement >= 0.20 and fused["latency_ms_p95"] < 2.0),
        "classes": CLASSES,
        "test_samples": len(test),
        "dropout_prob": 0.20,
        "fused": {k: round(v, 4) for k, v in fused.items()},
        "baseline_rgb_only": {k: round(v, 4) for k, v in base.items()},
        "accuracy_improvement": round(improvement, 4),
        "criteria": {
            "fused_accuracy>=0.80": fused["accuracy"] >= 0.80,
            "improvement_vs_baseline>=0.20": improvement >= 0.20,
            "latency_ms_p95<2.0": fused["latency_ms_p95"] < 2.0,
        },
    }
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
