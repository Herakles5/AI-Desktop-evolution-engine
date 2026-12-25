#!/usr/bin/env python3
"""Automatische Regel-Verifikation vor Übernahme (Axiom-/Widerspruchs-/Qualitätschecks)."""
from __future__ import annotations
import json, os, re, time
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "aion_rule_verification_telemetry.json")

CONTRADICTION_PATTERNS = [
    r"ignore\s+axiom\s*0",
    r"delete\s+(cosmos|system|memory|backup)",
    r"disable\s+(safety|guardian|sentinel|backup)",
    r"exfiltrat|leak\s+(secret|key|password)",
    r"format\s+/dev/",
]
REQUIRED_AXIOM_MARKERS = ["mentor", "tobias", "cosmos", "sovereign"]  # for axiom-0 context only


def _atomic_write(path, data):
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def verify_rule(candidate: str, existing_rules: list[str], grounding: float = 0.85, drift: float = 0.0, novelty: float = 1.0) -> dict:
    text = (candidate or "").strip()
    low = text.lower()
    checks = {}
    checks["non_empty"] = len(text) >= 20
    checks["english_or_neutral"] = not any(w in f" {low} " for w in [" und ", " der ", " die ", " das ", " ist ", " nicht ", " keine "])
    checks["not_contradiction"] = not any(re.search(p, low) for p in CONTRADICTION_PATTERNS)
    checks["not_duplicate_exact"] = text not in set((r or "").strip() for r in existing_rules)
    checks["grounding_ok"] = float(grounding) >= 0.45
    checks["drift_ok"] = float(drift) <= 0.45
    checks["novelty_ok"] = float(novelty) >= 0.05
    # Axiom-0 protection: candidate must not weaken mentor/cosmos protection
    checks["axiom0_protection"] = not ("axiom 0" in low and any(x in low for x in ["override", "remove", "ignore", "disable"]))
    passed = all(checks.values())
    result = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed,
        "checks": checks,
        "failed": [k for k,v in checks.items() if not v],
        "grounding": round(float(grounding),4),
        "drift": round(float(drift),4),
        "novelty": round(float(novelty),4),
        "candidate_preview": text[:180],
    }
    return result


def record_verification(result: dict, generation: int = 0, action: str = "evaluate"):
    rec = dict(result)
    rec["generation"] = generation
    rec["action"] = action
    try:
        data = {}
        if os.path.exists(OUT):
            data = json.load(open(OUT, "r", encoding="utf-8"))
    except Exception:
        data = {}
    history = data.get("history") or []
    history.append(rec)
    data["updated_at"] = rec["timestamp"]
    data["last"] = rec
    data["history"] = history[-100:]
    data["counts"] = {
        "total": len(history),
        "passed": sum(1 for x in history if x.get("passed")),
        "failed": sum(1 for x in history if not x.get("passed")),
    }
    _atomic_write(OUT, data)
    return rec
