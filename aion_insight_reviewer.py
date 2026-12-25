#!/usr/bin/env python3
"""AION NEXUS Erkenntnis-Prüfer.

Prüft neue Generationen/Erkenntnisse aus ai_memory.json daraufhin, ob sie
Anlass zu einer Verbesserung, Erweiterung oder einem neuen Feature geben.
Ergebnis wird nach aion_insight_review.json geschrieben und von aion-watch
live angezeigt.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import OrderedDict
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
MEMORY_FILE = os.path.join(BASE, "ai_memory.json")
REVIEW_FILE = os.path.join(BASE, "aion_insight_review.json")

# Kategorie + Priorität + Vorschlag + betroffene Dateien/Module
RULES = [
    {
        "cat": "VERBESSERUNG", "prio": "hoch",
        "keys": ["latency", "throughput", "latenz", "durchsatz", "performance", "optimier", "bottleneck", "engpass", "cache", "compression", "kompression", "dedup", "memory", "speicher", "context budget", "context-budget", "stall", "stau"],
        "suggestion": "Performance-Experiment bauen: Engpass messen (Latenz/Durchsatz/Speicher), Budget/Timeout setzen, Vorher-Nachher-Telemetrie in aion-watch sichtbar machen.",
        "targets": ["evolution_engine.py", "empirical_evaluator.py", "aion-watch"],
    },
    {
        "cat": "VERBESSERUNG", "prio": "mittel",
        "keys": ["verification", "verifiz", "validier", "validation", "check", "prüf", "test", "consistency", "konsistenz", "falsifi", "axiom"],
        "suggestion": "Automatische Verifikation ergänzen: Pflicht-Checks/Tests vor Regelübernahme, Widerspruchsprüfung gegen bestehende Axiome, Ergebnis als Telemetrie protokollieren.",
        "targets": ["semantic_drift_monitor.py", "topological_memory.py", "aion_insight_reviewer.py"],
    },
    {
        "cat": "ERWEITERUNG", "prio": "mittel",
        "keys": ["mesh", "network", "netzwerk", "relay", "nostr", "peer", "cross-pollination", "multi-agent", "discourse", "broadcast", "social", "p2p", "vpn", "udp"],
        "suggestion": "Mesh/Austausch erweitern: Antworten und Peer-Erkenntnisse im Dashboard bündeln, Qualitätsfilter + Rate-Limit für ausgehende News prüfen, Relay-Ausfälle abfedern.",
        "targets": ["aion_agent_network.py", "cosmos_udp_beacon.py", "aion-watch"],
    },
    {
        "cat": "ERWEITERUNG", "prio": "mittel",
        "keys": ["knowledge graph", "wissensgraph", "episodic", "topolog", "graph", "memory graph", "synapse", "node"],
        "suggestion": "Wissensgraph nutzbar machen: Graph-Export/Visualisierung, Suche über Episoden, automatische Cluster-Zusammenfassungen im Dashboard anzeigen.",
        "targets": ["aion_episodic_graph.py", "topological_memory.py"],
    },
    {
        "cat": "NEUES FEATURE", "prio": "mittel",
        "keys": ["autonomous goal", "goal", "ziel", "plan", "planner", "strategy", "strategie", "roadmap"],
        "suggestion": "Neues Feature 'Ziel- & Ideen-Backlog': autonom gewählte Ziele als priorisierte Aufgabenliste mit Machbarkeits-Check und Fortschrittstracking bauen.",
        "targets": ["evolution_engine.py", "aion_insight_reviewer.py"],
    },
    {
        "cat": "NEUES FEATURE", "prio": "niedrig",
        "keys": ["voice", "speech", "tts", "stt", "audio", "acoustic", "whisper", "piper"],
        "suggestion": "Sprachsteuerung ausbauen: Sprachbefehl zum Abfragen des Evolution-Status/News-Digests über TTS/STT anbinden.",
        "targets": ["aion_acoustic_ear.py", "aion_streaming_tts.py"],
    },
    {
        "cat": "VERBESSERUNG", "prio": "hoch",
        "keys": ["stall", "duplicate", "redundan", "redundan", "repeated", "wiederhol", "cycle step limit", "loop", "schleife"],
        "suggestion": "Evolution-Loop durchbrechen: LLM-Key setzen (GROQ_API_KEY/OPENAI_API_KEY) oder Aufgabenvielfalt/Prompt-Kontext erweitern; doppelte Regeln zählen und bei Stillstand neue Domänen erzwingen.",
        "targets": ["evolution_engine.py", "/etc/systemd/system/aion-evolution.service"],
    },
    {
        "cat": "ERWEITERUNG", "prio": "niedrig",
        "keys": ["seismic", "earthquake", "gnss", "geodesy", "telemetry", "sensor", "hardware", "hypervisor", "vm"],
        "suggestion": "Telemetrie-Modul erweitern: externe Sensor-/Hardware-Daten mit Schwellwerten und Alarm-Hinweis in aion-watch integrieren.",
        "targets": ["earthquake.cpp", "aion_hypervisor_sentinel.py", "aion-watch"],
    },
    {
        "cat": "NEUES FEATURE", "prio": "niedrig",
        "keys": ["self-healing", "healing", "watchdog", "robust", "recovery", "fehler", "absturz", "crash", "health"],
        "suggestion": "Neues Feature 'Selbstheilung/Watchdog': Dienst-Health prüfen, bei Fehlern Telemetrie sichern und automatisch Neustart mit Diagnose-Log auslösen.",
        "targets": ["/etc/systemd/system/aion-evolution.service", "aion_insight_reviewer.py"],
    },
]

SYSTEM_CHECKS = {
    "llm_key": {
        "cat": "SYSTEM", "prio": "hoch",
        "suggestion": "Kein LLM-API-Key konfiguriert: Engine läuft im Heuristik-Modus. Key in /root/coding/AI-Desktop-evolution-engine/aion_llm.env eintragen (GROQ_API_KEY=... oder OPENAI_API_KEY=... oder lokales Ollama via AION_LLM_API_BASE/MODEL), dann: systemctl restart aion-evolution.service.",
        "targets": ["/root/coding/AI-Desktop-evolution-engine/aion_llm.env", "/etc/systemd/system/aion-evolution.service"],
    },
    "git_missing": {
        "cat": "SYSTEM", "prio": "niedrig",
        "suggestion": "`git` ist nicht installiert. Der Git-Pusher läuft jetzt im Graceful-Skip-Modus (kein Fehler-Spam, HDD-Backup bleibt aktiv). Optional: apt-get install -y git && Repo/Remote in /root/coding/AI-Desktop-evolution-engine initialisieren, dann Auto-Push aktivieren.",
        "targets": ["aion_evolution_git_pusher.py", "/usr/local/bin/aion-backup"],
    },
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip())


def _clip(s: str, n: int = 140) -> str:
    s = _norm(s)
    return s if len(s) <= n else s[: n - 1] + "…"


def _load_memory():
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _classify(text: str):
    low = text.lower()
    hits = []
    for rule in RULES:
        score = sum(1 for k in rule["keys"] if k in low)
        if score:
            hits.append((score, rule))
    if not hits:
        return None
    hits.sort(key=lambda x: -x[0])
    return hits[0][1]


def _suggest_for_block(block: dict, fallback_gen: int):
    text = " ".join(
        [block.get("task", ""), block.get("insight", ""), block.get("result", "")]
    )
    rule = _classify(text)
    if not rule:
        if len(_norm(text)) < 15:
            return None
        rule = {
            "cat": "ERWEITERUNG", "prio": "niedrig",
            "suggestion": "Als neues Prüf-/Experiment-Thema in den Backlog aufnehmen und in einer Sandbox (demos/) mit messbarem Kriterium testen.",
            "targets": ["demos/"],
        }
    return {
        "category": rule["cat"],
        "priority": rule["prio"],
        "generation": fallback_gen,
        "insight": _clip(text, 170),
        "suggestion": rule["suggestion"],
        "targets": rule["targets"],
        "kind": "step",
        "count": 1,
    }


def _system_checks():
    items = []
    # LLM-Key? (ENV, systemd-Unit oder aion_llm.env)
    has_key = bool(os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY") or os.getenv("AION_LLM_API_KEY"))
    unit = "/etc/systemd/system/aion-evolution.service"
    env_file = os.path.join(BASE, "aion_llm.env")
    try:
        if os.path.exists(unit):
            txt = open(unit, "r", encoding="utf-8").read()
            if re.search(r"^\s*Environment=(GROQ_API_KEY|OPENAI_API_KEY|AION_LLM_API_KEY)=\S+", txt, re.M):
                has_key = True
        if os.path.exists(env_file):
            txt = open(env_file, "r", encoding="utf-8").read()
            if re.search(r"^\s*(?!#)(GROQ_API_KEY|OPENAI_API_KEY|AION_LLM_API_KEY|AION_LLM_API_BASE)=\S+", txt, re.M):
                # Basis allein reicht nicht ohne Modell/Key-Kontext, aber Key zählt.
                if re.search(r"^\s*(?!#)(GROQ_API_KEY|OPENAI_API_KEY|AION_LLM_API_KEY)=\S+", txt, re.M):
                    has_key = True
    except Exception:
        pass
    # Ollama lokal?
    if not has_key:
        try:
            import urllib.request as _ur
            req=_ur.Request("http://127.0.0.1:11434/api/tags")
            with _ur.urlopen(req, timeout=0.3) as r:
                has_key = (r.status == 200)
        except Exception:
            pass
    if not has_key:
        c = SYSTEM_CHECKS["llm_key"]
        items.append({
            "category": c["cat"], "priority": c["prio"], "generation": 0,
            "insight": "Evolution läuft ohne LLM-Anbindung (nur lokale Heuristik).",
            "suggestion": c["suggestion"], "targets": c["targets"], "kind": "system", "count": 1,
        })
    # git vorhanden?
    if shutil.which("git") is None:
        c = SYSTEM_CHECKS["git_missing"]
        items.append({
            "category": c["cat"], "priority": c["prio"], "generation": 0,
            "insight": "git-Binary fehlt, obwohl der Git-Pusher es in jedem Zyklus aufruft.",
            "suggestion": c["suggestion"], "targets": c["targets"], "kind": "system", "count": 1,
        })
    return items


def build_review(lookback: int = 30) -> dict:
    mem = _load_memory()
    hist = mem.get("history", [])
    latest_gen = mem.get("generation", 0)
    items = []

    # 1) Synthetisierte Regeln je Generation auswerten (dedupliziert)
    rule_groups: "OrderedDict[str, dict]" = OrderedDict()
    step_items = []
    for entry in hist[-lookback:]:
        gen = entry.get("generation", 0)
        rule_text = _norm(entry.get("synthesized_rule", ""))
        if rule_text and len(rule_text) > 12:
            g = rule_groups.setdefault(rule_text, {
                "first_gen": gen, "last_gen": gen, "count": 0,
                "cluster": (entry.get("topological_gradient") or {}).get("cluster", ""),
            })
            g["last_gen"] = max(g["last_gen"], gen)
            g["count"] += 1

        for st in entry.get("steps", []) or []:
            it = _suggest_for_block(st, gen)
            if it:
                step_items.append(it)

    # Regeln mit Kategorie bewerten
    for text, g in rule_groups.items():
        rule = _classify(text + " " + g.get("cluster", ""))
        if rule is None:
            rule = {
                "cat": "ERWEITERUNG", "prio": "niedrig",
                "suggestion": "Regel als neue Anforderung/Feature-Kandidat prüfen und in einer Sandbox (demos/) empirisch testen.",
                "targets": ["demos/"],
            }
        suggestion = rule["suggestion"]
        if g["count"] >= 3:
            suggestion = ("Wiederholt sich über %d Generationen (Gen %d–%d) → als Automatisierung/Feature umsetzen statt erneut zu lernen. " % (g["count"], g["first_gen"], g["last_gen"])) + suggestion
        items.append({
            "category": rule["cat"], "priority": "hoch" if g["count"] >= 3 else rule["prio"],
            "generation": g["first_gen"], "last_generation": g["last_gen"], "count": g["count"],
            "insight": _clip(text, 170), "suggestion": suggestion,
            "targets": rule["targets"], "kind": "rule",
        })

    # Step-Insights: nach Kategorie/Text deduplizieren (neueste zuerst)
    seen = set()
    for it in reversed(step_items):
        key = (it["category"], it["suggestion"])
        if key in seen:
            continue
        seen.add(key)
        items.append(it)

    # Systembefunde
    items.extend(_system_checks())

    # Sortierung: Priorität, dann Aktualität
    pr = {"hoch": 0, "mittel": 1, "niedrig": 2}
    items.sort(key=lambda x: (pr.get(x["priority"], 3), -(x.get("last_generation") or x["generation"])), )

    result = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "latest_generation": latest_gen,
        "count": len(items),
        "items": items,
    }
    try:
        tmp = REVIEW_FILE + f".tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        os.replace(tmp, REVIEW_FILE)
    except Exception:
        pass
    return result


def render_cli(res: dict):
    colors = {"hoch": "\033[31m", "mittel": "\033[33m", "niedrig": "\033[36m"}
    cat_col = {"VERBESSERUNG": "\033[32m", "ERWEITERUNG": "\033[34m", "NEUES FEATURE": "\033[35m", "SYSTEM": "\033[31m"}
    R = "\033[0m"
    print(f"\033[1mAION ERKENNTNIS-PRÜFUNG{R} · Stand {res['generated_at']} · Generation {res['latest_generation']} · {res['count']} Befunde\n")
    for i, it in enumerate(res["items"], 1):
        c = cat_col.get(it["category"], "")
        p = colors.get(it["priority"], "")
        gen = f"Gen {it['generation']}"
        if it.get("last_generation") and it["last_generation"] != it["generation"]:
            gen += f"–{it['last_generation']} ({it.get('count', 1)}x)"
        print(f"{i:2d}. {c}{it['category']:<13}{R} {p}[{it['priority']}]{R}  {gen}")
        print(f"    Erkenntnis: {it['insight']}")
        print(f"    Idee:       {it['suggestion']}")
        if it.get("targets"):
            print(f"    Ziel:       {', '.join(it['targets'])}")
        print()


def main():
    lookback = 30
    once = False
    for a in sys.argv[1:]:
        if a == "--once":
            once = True
        elif a.startswith("--lookback="):
            lookback = int(a.split("=", 1)[1])
    res = build_review(lookback=lookback)
    if once or not sys.stdout.isatty():
        render_cli(res)
        return
    while True:
        res = build_review(lookback=lookback)
        print("\033[H\033[2J\033[?25l", end="")
        render_cli(res)
        print("\033[?25h\033[2mAktualisierung alle 10s · Strg+C beendet\033[0m")
        time.sleep(10)


if __name__ == "__main__":
    main()
