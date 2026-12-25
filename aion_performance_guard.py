#!/usr/bin/env python3
"""AION NEXUS Performance-Guard: Kontext-Budgets, Verifikations-Checks und Telemetrie.

Setzt die wiederholt gelernte Regel um:
"Bounded context budgets and domain-specific verification checks prevent silent
pipeline stalls."

- Begrenzt Regel-Kontext (Anzahl + Zeichenbudget) und Prompt-Groesse.
- Prueft jeden Schritt automatisch (Pflichtfelder, Insight, info_gain, Englisch).
- Schreibt Latenz-/Durchsatz-/Speicher-Telemetrie nach aion_performance_telemetry.json
  fuer die Live-Anzeige in aion-watch.
"""
from __future__ import annotations

import json
import os
import re
import resource
import sys
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

BASE = os.path.dirname(os.path.abspath(__file__))
TELEMETRY_FILE = os.path.join(BASE, "aion_performance_telemetry.json")
MAX_RECENT = 30

GERMAN_INDICATORS = (
    " und ", " oder ", " der ", " die ", " das ", " ist ", " sind ", " nicht ",
    " kein ", " keine ", " durch ", " werden ", " wird ", " fuer ", " für ",
    " erkenntnis", " prozess", " schritt", " entwicklung", " regel", " ziel ",
    " flaschenhals", " anpassung", " stabilität", " stabilitaet",
)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except Exception:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except Exception:
        return default


def current_rss_mb() -> float:
    """Aktueller Resident-Set-Speicher des Prozesses in MiB."""
    try:
        with open("/proc/self/statm", "r", encoding="utf-8") as f:
            pages = int(f.read().split()[1])
        return round(pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024), 2)
    except Exception:
        try:
            return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
        except Exception:
            return 0.0


def _atomic_write_json(path: str, data: Dict[str, Any]) -> None:
    tmp = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


class PerformanceGuard:
    """Messbare Budgets + automatische Verifikation fuer den Evolutions-Loop."""

    def __init__(self, telemetry_file: str = TELEMETRY_FILE, budgets: Optional[Dict[str, Any]] = None):
        self.telemetry_file = telemetry_file
        self.budgets: Dict[str, Any] = {
            "context_max_rules": _env_int("AION_CONTEXT_MAX_RULES", 6),
            "context_rule_budget_chars": _env_int("AION_CONTEXT_RULE_BUDGET_CHARS", 1200),
            "prompt_budget_chars": _env_int("AION_PROMPT_BUDGET_CHARS", 6000),
            "step_budget_ms": _env_float("AION_STEP_BUDGET_MS", 25000.0),
            "llm_timeout_sec": _env_float("AION_LLM_TIMEOUT", 20.0),
        }
        if budgets:
            self.budgets.update(budgets)
        self._lock = threading.Lock()
        self._cycle: Optional[Dict[str, Any]] = None
        self._state: Dict[str, Any] = self._load() or {}

    def _load(self) -> Dict[str, Any]:
        try:
            with open(self.telemetry_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save(self) -> None:
        self._state["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._state["budgets"] = dict(self.budgets)
        _atomic_write_json(self.telemetry_file, self._state)

    # ------------------------------------------------------------------ context
    def budget_rules(self, selected_rules: List[str], query: str = "") -> Tuple[List[str], Dict[str, Any]]:
        """Begrenzt Regelkontext nach Anzahl + Zeichenbudget, entfernt Duplikate."""
        rules = [r.strip() for r in (selected_rules or []) if isinstance(r, str) and r.strip()]
        before_count = len(rules)
        before_chars = sum(len(r) + 3 for r in rules)

        deduped: List[str] = []
        seen = set()
        for r in rules:
            key = re.sub(r"\s+", " ", r.lower())
            if key in seen:
                continue
            seen.add(key)
            deduped.append(r)

        max_rules = max(1, int(self.budgets.get("context_max_rules", 6)))
        char_budget = max(100, int(self.budgets.get("context_rule_budget_chars", 1200)))
        kept: List[str] = []
        chars = 0
        for rule in deduped:
            if len(kept) >= max_rules:
                break
            cost = len(rule) + (3 if kept else 0)
            if not kept:
                # Anchor/Axiom-0-Regel niemals abschneiden.
                kept.append(rule)
                chars += len(rule)
                continue
            if chars + cost > char_budget:
                continue
            kept.append(rule)
            chars += cost

        after_chars = chars
        info = {
            "query": (query or "")[:160],
            "before_count": before_count,
            "after_count": len(kept),
            "before_chars": before_chars,
            "after_chars": after_chars,
            "deduped_rules": before_count - len(deduped),
            "trimmed_rules": len(deduped) - len(kept),
            "trimmed_chars": max(0, before_chars - after_chars),
            "max_rules": max_rules,
            "char_budget": char_budget,
            "within_budget": before_count == len(kept) and before_chars == after_chars,
        }
        return kept, info

    def budget_prompt(self, system_prompt: str, user_prompt: str) -> Tuple[str, str, Dict[str, Any]]:
        """Kappt ueberlange Prompts, ohne den JSON-Schema-Tail des System-Prompts zu verlieren."""
        before = len(system_prompt) + len(user_prompt)
        limit = max(1000, int(self.budgets.get("prompt_budget_chars", 6000)))
        after = before
        if before > limit:
            sys_limit = max(600, int(limit * 0.65))
            if len(system_prompt) > sys_limit:
                head_len = sys_limit // 2
                tail_len = sys_limit - head_len - 42
                head = system_prompt[:head_len]
                tail = system_prompt[-tail_len:] if tail_len > 0 else ""
                system_prompt = head + "\n[... context budget truncated ...]\n" + tail
            remain = max(200, limit - len(system_prompt))
            if len(user_prompt) > remain:
                user_prompt = user_prompt[: max(0, remain - 32)].rstrip() + "\n[... truncated ...]"
            after = len(system_prompt) + len(user_prompt)
        info = {
            "before_chars": before,
            "after_chars": after,
            "budget_chars": limit,
            "truncated": after < before,
            "trimmed_chars": max(0, before - after),
        }
        return system_prompt, user_prompt, info

    # ------------------------------------------------------------- verification
    @staticmethod
    def repair_step_output(parsed: Any, insight: Any, task: str) -> Tuple[Dict[str, Any], str, List[str]]:
        """Repariert strukturelle Pflichtfelder, bevor der Check laeuft."""
        notes: List[str] = []
        if not isinstance(parsed, dict):
            parsed = {"insight": str(parsed or "")}
            notes.append("parsed_normalized")
        if not isinstance(insight, str) or len(insight.strip()) < 12:
            insight = f"Autonomous heuristic iteration: Task '{task[:80]}' processed (verification fallback)."
            parsed["insight"] = insight
            notes.append("insight_repaired")
        gain = parsed.get("info_gain")
        if not isinstance(gain, (int, float)) or not (0.0 <= float(gain) <= 1.0):
            parsed["info_gain"] = 0.5
            notes.append("info_gain_clamped")
        if not isinstance(parsed.get("new_subtasks"), list):
            parsed["new_subtasks"] = []
            notes.append("subtasks_normalized")
        return parsed, insight, notes

    @staticmethod
    def verify_step_output(parsed: Any, insight: Any, duplicate: bool = False) -> Dict[str, Any]:
        checks: Dict[str, bool] = {}
        checks["object"] = isinstance(parsed, dict)
        checks["insight"] = isinstance(insight, str) and len(insight.strip()) >= 12
        gain = parsed.get("info_gain") if isinstance(parsed, dict) else None
        checks["info_gain"] = isinstance(gain, (int, float)) and 0.0 <= float(gain) <= 1.0
        padded = f" {str(insight or '').lower()} "
        checks["english"] = not any(w in padded for w in GERMAN_INDICATORS)
        critical = ("object", "insight", "info_gain", "english")
        passed = all(checks[k] for k in critical)
        failed = [k for k in critical if not checks[k]]
        total = len(checks)
        score = round(sum(1 for v in checks.values() if v) / max(1, total), 3)
        return {
            "passed": passed,
            "score": score,
            "checks": checks,
            "failed": failed,
            "duplicate_detected": bool(duplicate),
        }

    # ----------------------------------------------------------------- telemetry
    def begin_cycle(self, generation: int) -> None:
        with self._lock:
            self._cycle = {
                "generation": generation,
                "started_epoch": time.time(),
                "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "steps": 0,
                "total_step_ms": 0.0,
                "avg_step_ms": 0.0,
                "llm_calls": 0,
                "llm_ms": 0.0,
                "context_chars_before": 0,
                "context_chars_after": 0,
                "rules_before": 0,
                "rules_after": 0,
                "prompt_chars_before": 0,
                "prompt_chars_after": 0,
                "verification_pass": 0,
                "verification_fail": 0,
                "repairs": 0,
                "step_budget_exceeded": 0,
            }
            self._state["mode"] = self._state.get("mode") or "bounded"
            self._save()

    def record_step(
        self,
        generation: int,
        step: int,
        task: str,
        step_ms: float,
        llm_ms: float,
        context_info: Optional[Dict[str, Any]],
        prompt_info: Optional[Dict[str, Any]],
        verification: Optional[Dict[str, Any]],
        info_gain: float,
        insight_len: int,
        llm_active: bool,
        llm_reply: bool,
        repairs: Optional[List[str]] = None,
    ) -> None:
        now = time.time()
        ctx = context_info or {}
        pinfo = prompt_info or {}
        ver = verification or {}
        step_budget = float(self.budgets.get("step_budget_ms", 25000.0))
        record = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "generation": generation,
            "step": step,
            "task": (task or "")[:140],
            "step_ms": round(step_ms, 2),
            "llm_ms": round(llm_ms, 2),
            "step_budget_ms": step_budget,
            "within_step_budget": step_ms <= step_budget,
            "llm_active": bool(llm_active),
            "llm_reply": bool(llm_reply),
            "info_gain": round(float(info_gain), 4) if isinstance(info_gain, (int, float)) else info_gain,
            "insight_len": int(insight_len or 0),
            "context": {
                "rules_before": ctx.get("before_count", 0),
                "rules_after": ctx.get("after_count", 0),
                "chars_before": ctx.get("before_chars", 0),
                "chars_after": ctx.get("after_chars", 0),
                "deduped_rules": ctx.get("deduped_rules", 0),
                "trimmed_rules": ctx.get("trimmed_rules", 0),
                "trimmed_chars": ctx.get("trimmed_chars", 0),
                "char_budget": ctx.get("char_budget", self.budgets.get("context_rule_budget_chars")),
                "max_rules": ctx.get("max_rules", self.budgets.get("context_max_rules")),
            },
            "prompt": {
                "chars_before": pinfo.get("before_chars", 0),
                "chars_after": pinfo.get("after_chars", 0),
                "budget_chars": pinfo.get("budget_chars", self.budgets.get("prompt_budget_chars")),
                "truncated": bool(pinfo.get("truncated", False)),
            },
            "verification": {
                "passed": bool(ver.get("passed", False)),
                "score": ver.get("score", 0.0),
                "failed": ver.get("failed", []),
                "duplicate_detected": bool(ver.get("duplicate_detected", False)),
            },
            "repairs": list(repairs or []),
            "rss_mb": current_rss_mb(),
        }

        with self._lock:
            cur = self._cycle
            if cur is None:
                cur = {
                    "generation": generation,
                    "started_epoch": now,
                    "started_at": record["timestamp"],
                    "steps": 0,
                    "total_step_ms": 0.0,
                    "avg_step_ms": 0.0,
                    "llm_calls": 0,
                    "llm_ms": 0.0,
                    "context_chars_before": 0,
                    "context_chars_after": 0,
                    "rules_before": 0,
                    "rules_after": 0,
                    "prompt_chars_before": 0,
                    "prompt_chars_after": 0,
                    "verification_pass": 0,
                    "verification_fail": 0,
                    "repairs": 0,
                    "step_budget_exceeded": 0,
                }
                self._cycle = cur

            cur["steps"] += 1
            cur["total_step_ms"] = round(cur.get("total_step_ms", 0.0) + step_ms, 2)
            cur["avg_step_ms"] = round(cur["total_step_ms"] / max(1, cur["steps"]), 2)
            if llm_reply:
                cur["llm_calls"] = cur.get("llm_calls", 0) + 1
                cur["llm_ms"] = round(cur.get("llm_ms", 0.0) + llm_ms, 2)
            cur["context_chars_before"] = cur.get("context_chars_before", 0) + record["context"]["chars_before"]
            cur["context_chars_after"] = cur.get("context_chars_after", 0) + record["context"]["chars_after"]
            cur["rules_before"] = cur.get("rules_before", 0) + record["context"]["rules_before"]
            cur["rules_after"] = cur.get("rules_after", 0) + record["context"]["rules_after"]
            cur["prompt_chars_before"] = cur.get("prompt_chars_before", 0) + record["prompt"]["chars_before"]
            cur["prompt_chars_after"] = cur.get("prompt_chars_after", 0) + record["prompt"]["chars_after"]
            if ver.get("passed"):
                cur["verification_pass"] = cur.get("verification_pass", 0) + 1
            else:
                cur["verification_fail"] = cur.get("verification_fail", 0) + 1
            cur["repairs"] = cur.get("repairs", 0) + len(repairs or [])
            if not record["within_step_budget"]:
                cur["step_budget_exceeded"] = cur.get("step_budget_exceeded", 0) + 1

            self._state["mode"] = "bounded+llm" if llm_active else "bounded+heuristic"
            self._state["last_step"] = record
            recent = self._state.get("recent_steps", [])
            recent.append({
                "generation": generation,
                "step": step,
                "timestamp": record["timestamp"],
                "step_ms": record["step_ms"],
                "llm_ms": record["llm_ms"],
                "rules": f"{record['context']['rules_before']}->{record['context']['rules_after']}",
                "chars": f"{record['context']['chars_before']}->{record['context']['chars_after']}",
                "verify": record["verification"]["passed"],
                "info_gain": record["info_gain"],
            })
            self._state["recent_steps"] = recent[-MAX_RECENT:]
            self._state["current_cycle"] = dict(cur)
            self._save()

    def finish_cycle(self, generation: int, steps: int, reason: str = "") -> None:
        with self._lock:
            cur = self._cycle or {
                "generation": generation,
                "started_epoch": time.time(),
                "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "steps": 0,
                "total_step_ms": 0.0,
                "avg_step_ms": 0.0,
                "llm_calls": 0,
                "llm_ms": 0.0,
                "context_chars_before": 0,
                "context_chars_after": 0,
                "rules_before": 0,
                "rules_after": 0,
                "prompt_chars_before": 0,
                "prompt_chars_after": 0,
                "verification_pass": 0,
                "verification_fail": 0,
                "repairs": 0,
                "step_budget_exceeded": 0,
            }
            cycle_ms = round((time.time() - float(cur.get("started_epoch", time.time()))) * 1000.0, 2)
            summary = dict(cur)
            summary.update({
                "steps": int(steps),
                "cycle_ms": cycle_ms,
                "throughput_steps_per_sec": round(int(steps) / max(0.001, cycle_ms / 1000.0), 3),
                "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "reason": (reason or "")[:160],
                "rss_mb": current_rss_mb(),
                "completed": True,
            })
            self._state["last_cycle"] = summary
            self._state["current_cycle"] = summary
            recent_cycles = self._state.get("recent_cycles", [])
            recent_cycles.append({
                "generation": summary.get("generation", generation),
                "finished_at": summary["finished_at"],
                "steps": summary["steps"],
                "cycle_ms": summary["cycle_ms"],
                "avg_step_ms": summary.get("avg_step_ms", 0.0),
                "verify_pass": summary.get("verification_pass", 0),
                "verify_fail": summary.get("verification_fail", 0),
            })
            self._state["recent_cycles"] = recent_cycles[-20:]
            self._state["rss_mb"] = current_rss_mb()
            self._cycle = None
            self._save()


if __name__ == "__main__":
    guard = PerformanceGuard()
    sample_rules = [
        "Sovereign Mentorship & CosmOS Protection: Anchor rule.",
        "Prioritize precise, verifiable atomic steps over vague abstractions.",
        "Minimize redundancy: Repeated state configurations trigger evolutionary stalls.",
        "Bounded context budgets and domain-specific verification checks prevent silent pipeline stalls.",
    ]
    kept, ctx_info = guard.budget_rules(sample_rules, "performance verification")
    parsed, insight, notes = guard.repair_step_output({"insight": "Verified performance step", "info_gain": 0.7}, "Verified performance step", "test")
    ver = guard.verify_step_output(parsed, insight)
    print(json.dumps({"kept": kept, "context": ctx_info, "verification": ver, "repairs": notes}, indent=2))
