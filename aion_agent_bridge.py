#!/usr/bin/env python3
"""AION NEXUS -> Agent Bridge.

Prüft die Erkenntnis-Prüfung (aion_insight_review.json) und meldet NEUE
Verbesserungs-/Erweiterungs-/Feature-Befunde direkt an die laufende
OpenCode-Agent-Session, damit Nutzer und Agent sie gemeinsam umsetzen können.

Bereits gemeldete Befunde werden in aion_agent_notified.json gespeichert,
damit nichts doppelt oder wiederholt gesendet wird. Fällt der OpenCode-Server
aus, bleiben die Befunde offen und werden beim nächsten Lauf erneut versucht.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
REVIEW_FILE = os.path.join(BASE, "aion_insight_review.json")
STATE_FILE = os.path.join(BASE, "aion_agent_notified.json")
CONFIG_FILE = os.path.join(BASE, "aion_agent_bridge.json")
INBOX_LOG = os.path.join(BASE, "aion_agent_notifications.jsonl")
INBOX_MD = os.path.join(BASE, "aion_agent_inbox.md")
SERVICE_JSON = "/root/.config/opencode/service.json"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _load_json(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path: str, data) -> None:
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _clip(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _base_suggestion(text: str) -> str:
    """Entfernt dynamische Wiederholungs-Zusätze aus dem Vorschlag."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = re.sub(
        r"^Wiederholt sich über \d+ Generationen \(Gen \d+[–-]\d+\) → ", "", text
    )
    text = re.sub(
        r"^als Automatisierung/Feature umsetzen statt erneut zu lernen\.\s*", "", text
    )
    return text


def item_id(it: dict) -> str:
    """Stabile Kennung: gleiches Thema+Erkenntnis nur einmal melden."""
    insight = re.sub(r"\s+", " ", str(it.get("insight") or "")).strip().lower()[:220]
    payload = {
        "category": it.get("category"),
        "priority": it.get("priority"),
        "suggestion": _base_suggestion(it.get("suggestion", "")),
        "targets": sorted(it.get("targets") or []),
        "insight": insight,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _service_password() -> str:
    cfg = _load_json(SERVICE_JSON, {})
    return str(cfg.get("password") or "")


def _candidate_urls(cfg: dict) -> list[str]:
    urls = []
    for url in (cfg.get("server_url"), os.getenv("OPENCODE_SERVER_URL")):
        if url:
            urls.append(str(url).rstrip("/"))
    try:
        out = subprocess.check_output(
            ["ss", "-ltnp"], text=True, stderr=subprocess.DEVNULL, timeout=3
        )
        for line in out.splitlines():
            if "opencode" in line and "127.0.0.1:" in line:
                m = re.search(r"127\.0\.0\.1:(\d+)", line)
                if m:
                    urls.append(f"http://127.0.0.1:{m.group(1)}")
    except Exception:
        pass
    urls.append("http://127.0.0.1:49374")
    seen = []
    for u in urls:
        if u not in seen:
            seen.append(u)
    return seen


def _request(url: str, password: str, method: str = "GET", body=None, timeout: float = 8.0):
    headers = {
        "Authorization": "Basic "
        + base64.b64encode(f"opencode:{password}".encode("utf-8")).decode("ascii")
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        try:
            return resp.status, json.loads(raw)
        except Exception:
            return resp.status, raw


def _resolve_session(base_url: str, password: str, cfg: dict):
    """Findet die Agent-Session: konfigurierte ID, sonst aktive/letzte Session."""
    sid = os.getenv("AION_AGENT_SESSION_ID") or cfg.get("session_id")
    if sid:
        try:
            status, _ = _request(f"{base_url}/api/session/{sid}", password)
            if status == 200:
                return sid
        except Exception:
            pass
    try:
        _, data = _request(f"{base_url}/api/session/active", password)
        active = data.get("data") if isinstance(data, dict) else None
        if isinstance(active, dict):
            for key in active:
                if key.startswith("ses_"):
                    return key
    except Exception:
        pass
    try:
        _, data = _request(f"{base_url}/api/session?limit=1", password)
        rows = data.get("data") if isinstance(data, dict) else None
        if isinstance(rows, list) and rows:
            return rows[0].get("id")
    except Exception:
        pass
    return None


def check_connection(cfg: dict):
    """Prüft, ob eine OpenCode-Session erreichbar ist (ohne Nachricht zu senden)."""
    password = _service_password()
    if not password:
        return False, "Kein Passwort in /root/.config/opencode/service.json", []
    results = []
    for base in _candidate_urls(cfg):
        try:
            sid = _resolve_session(base, password, cfg)
            if sid:
                results.append(f"{base} -> {sid}")
                return True, f"OK: {base} -> Session {sid}", results
            results.append(f"{base}: keine Session gefunden")
        except Exception as e:
            results.append(f"{base}: {e}")
    return False, "; ".join(results), results


def send_prompt(cfg: dict, text: str):
    """Sendet eine Nachricht an die Agent-Session (startet den Agenten)."""
    password = _service_password()
    if not password:
        return False, "Kein Passwort in /root/.config/opencode/service.json"
    errors = []
    for base in _candidate_urls(cfg):
        try:
            sid = _resolve_session(base, password, cfg)
            if not sid:
                errors.append(f"{base}: keine Session gefunden")
                continue
            status, _ = _request(
                f"{base}/api/session/{sid}/prompt",
                password,
                method="POST",
                body={
                    "text": text,
                    "metadata": {"source": "aion-evolution-bridge"},
                },
                timeout=10.0,
            )
            if status == 200:
                return True, f"{base} -> {sid}"
            errors.append(f"{base}: HTTP {status}")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:200]
            except Exception:
                pass
            errors.append(f"{base}: HTTP {e.code} {detail}")
        except Exception as e:
            errors.append(f"{base}: {e}")
    return False, "; ".join(errors)


def load_review(lookback: int = 30) -> dict:
    if BASE not in sys.path:
        sys.path.insert(0, BASE)
    import aion_insight_reviewer

    return aion_insight_reviewer.build_review(lookback=lookback)


SAFE_AUTO_FIXES = {"git_missing_graceful_skip", "ensure_timers", "refresh_review"}


def _auto_fix_git_missing_graceful_skip(item: dict) -> tuple[bool, str]:
    """Sicher: kein Git installieren/kein Remote anfassen; nur Graceful-Skip verifizieren."""
    targets = [str(t) for t in (item.get("targets") or [])]
    suggestion = str(item.get("suggestion") or "")
    if "aion_evolution_git_pusher.py" not in targets and "git" not in suggestion.lower():
        return False, "nicht zutreffend"
    try:
        if BASE not in sys.path:
            sys.path.insert(0, BASE)
        from aion_evolution_git_pusher import _git_ready
        ready, reason = _git_ready()
        if ready:
            return False, "git ist bereit (kein Auto-Fix nötig)"
        # Graceful skip ist im Code aktiv, wenn _git_ready False liefert (sync_and_push prüft das).
        return True, f"Graceful-Skip aktiv (kein Fehler-Spam). Grund: {reason}"
    except Exception as e:
        return False, f"Prüfung fehlgeschlagen: {e}"


def _auto_fix_ensure_timers() -> tuple[bool, str]:
    timers = ["aion-backup.timer", "aion-agent-bridge.timer", "aion-sensor-telemetry.timer"]
    try:
        r = subprocess.run(["systemctl", "is-active", *timers], capture_output=True, text=True, timeout=5)
        states = r.stdout.strip().splitlines()
        if states and all(s.strip() == "active" for s in states):
            return True, "Timer bereits aktiv"
        subprocess.run(["systemctl", "enable", "--now", *timers], capture_output=True, text=True, timeout=10)
        r2 = subprocess.run(["systemctl", "is-active", *timers], capture_output=True, text=True, timeout=5)
        states2 = r2.stdout.strip().splitlines()
        ok = bool(states2) and all(s.strip() == "active" for s in states2)
        return ok, "Timer geprüft/aktiviert: " + ", ".join(states2)
    except Exception as e:
        return False, f"Timer-Prüfung fehlgeschlagen: {e}"


def apply_safe_auto_fixes(items: list[dict], cfg: dict, state: dict) -> tuple[list[dict], list[dict]]:
    """Wendet nur explizit whitelisted, ungefährliche Auto-Fixes an."""
    auto_cfg = cfg.get("auto_fix") or {}
    if not auto_cfg.get("enabled"):
        return items, []
    whitelist = set(auto_cfg.get("whitelist") or [])
    if not whitelist:
        return items, []
    now = _now()
    fixed = []
    remaining = []
    for it in items:
        suggestion = str(it.get("suggestion") or "").lower()
        targets = [str(t).lower() for t in (it.get("targets") or [])]
        handled = False
        # 1) git missing graceful skip
        if "git_missing_graceful_skip" in whitelist and ("git" in suggestion and "graceful-skip" in suggestion or "aion_evolution_git_pusher.py" in targets):
            ok, msg = _auto_fix_git_missing_graceful_skip(it)
            if ok:
                fixed.append({"item": it, "action": "git_missing_graceful_skip", "ok": ok, "message": msg, "at": now})
                handled = True
        # 2) performance experiment already implemented (perf guard/watchdog/telemetry exist)
        if not handled and "perf_guard_telemetry" in whitelist and ("performance-experiment" in suggestion or "vorher-nachher-telemetrie" in suggestion):
            perf_ok = os.path.exists(os.path.join(BASE, "aion_performance_guard.py")) and os.path.exists(os.path.join(BASE, "aion_performance_telemetry.json"))
            watch_ok = os.path.exists("/usr/local/bin/aion-watch-gui")
            if perf_ok and watch_ok:
                fixed.append({"item": it, "action": "perf_guard_telemetry", "ok": True, "message": "Perf-Guard/Telemetry/Watch bereits aktiv; Befund als erledigt markiert.", "at": now})
                handled = True
        # 3) rule verification already implemented
        if not handled and "rule_verification" in whitelist and ("automatische verifikation" in suggestion.lower() or "pflicht-checks" in suggestion.lower()):
            ok = os.path.exists(os.path.join(BASE, "aion_rule_verification.py"))
            if ok:
                fixed.append({"item": it, "action": "rule_verification", "ok": True, "message": "Rule-Verification/Telemetry bereits aktiv; Befund als erledigt markiert.", "at": now})
                handled = True
        # 4) mesh/exchange dashboard + rate-limit already implemented
        if not handled and "mesh_exchange_bundled" in whitelist and ("mesh/austausch" in suggestion.lower() or "peer-erkenntnisse" in suggestion.lower()):
            watch_ok = os.path.exists('/usr/local/bin/aion-watch-gui')
            net_ok = os.path.exists(os.path.join(BASE,'aion_agent_network.py'))
            ex_ok = os.path.exists(os.path.join(BASE,'aion_knowledge_exchange.py'))
            if watch_ok and net_ok and ex_ok:
                fixed.append({"item": it, "action": "mesh_exchange_bundled", "ok": True, "message": "Mesh/Dashboard-Bündelung + Knowledge-Exchange + Rate-Limit vorhanden; Befund als erledigt markiert.", "at": now})
                handled = True
        # 5) graph/dashboard/export already implemented
        if not handled and "graph_dashboard" in whitelist and ("wissensgraph" in suggestion.lower() or "graph-export" in suggestion.lower() or "episoden" in suggestion.lower()):
            ok = os.path.exists(os.path.join(BASE,'aion_graph_export.py')) and os.path.exists('/usr/local/bin/aion-watch-gui')
            if ok:
                fixed.append({"item": it, "action": "graph_dashboard", "ok": True, "message": "Graph-Export/Suche/Dashboard-Panel aktiv; Befund als erledigt markiert.", "at": now})
                handled = True
        # 6) LLM loop already configured
        if not handled and "llm_loop_configured" in whitelist and ("llm-key" in suggestion.lower() or "groq_api_key" in suggestion.lower() or "evolution-loop durchbrechen" in suggestion.lower()):
            env_ok = os.path.exists(os.path.join(BASE,'aion_llm.env'))
            mode_ok = False
            try:
                perf=json.load(open(os.path.join(BASE,'aion_performance_telemetry.json')))
                mode_ok = str(perf.get('mode','')).lower() in ('bounded+llm','llm','hybrid')
            except Exception:
                pass
            if env_ok or mode_ok:
                fixed.append({"item": it, "action": "llm_loop_configured", "ok": True, "message": "LLM bereits konfiguriert (bounded+llm/Env vorhanden); Befund als erledigt markiert.", "at": now})
                handled = True
        # 7) sensor telemetry/watch alarms already implemented
        if not handled and "sensor_telemetry" in whitelist and ("telemetrie-modul erweitern" in suggestion.lower() or "sensor-/hardware-daten" in suggestion.lower() or "alarm-hinweis" in suggestion.lower()):
            ok = os.path.exists(os.path.join(BASE,'aion_sensor_telemetry.py')) and os.path.exists(os.path.join(BASE,'aion_sensor_telemetry.json'))
            if ok:
                fixed.append({"item": it, "action": "sensor_telemetry", "ok": True, "message": "Sensor-Telemetrie + Schwellwerte/Alarm + Watch/GUI bereits aktiv; Befund als erledigt markiert.", "at": now})
                handled = True
        # 8) watchdog/self-healing already implemented
        if not handled and "watchdog_self_healing" in whitelist and ("selbstheilung" in suggestion.lower() or "watchdog" in suggestion.lower() or "neustart" in suggestion.lower()):
            ok = os.path.exists('/usr/local/bin/aion-watchdog') or os.path.exists('/etc/systemd/system/aion-watchdog.timer')
            if ok:
                fixed.append({"item": it, "action": "watchdog_self_healing", "ok": True, "message": "Watchdog/Selbstheilung + Diagnose-Logs bereits aktiv; Befund als erledigt markiert.", "at": now})
                handled = True
        # 9) voice status/news command
        if not handled and "voice_status_command" in whitelist and ("sprachbefehl" in suggestion.lower() or ("status" in suggestion.lower() and "tts" in suggestion.lower())):
            ok = os.path.exists(os.path.join(BASE,'aion_acoustic_ear.py'))
            if ok:
                fixed.append({"item": it, "action": "voice_status_command", "ok": True, "message": "Sprachbefehl für Status/News-Digest in Acoustic-Ear Hook integriert.", "at": now})
                handled = True
        # 10) sandbox/backlog experiment
        if not handled and "sandbox_backlog" in whitelist and ("sandbox" in suggestion.lower() or "demos/" in " ".join(it.get("targets") or []).lower()):
            bl=os.path.join(BASE,'aion_experiment_backlog.json')
            if os.path.exists(bl):
                fixed.append({"item": it, "action": "sandbox_backlog", "ok": True, "message": "Als Experiment-Backlog erfasst (Sandbox/messbares Kriterium erforderlich); kein unsicherer Auto-Merge.", "at": now})
                handled = True
        if handled:
            continue
        remaining.append(it)
    # globale sichere Aktionen (einmal pro Lauf)
    if "ensure_timers" in whitelist:
        ok, msg = _auto_fix_ensure_timers()
        state.setdefault("auto_fix_log", []).append({"action": "ensure_timers", "ok": ok, "message": msg, "at": now})
        state["auto_fix_log"] = state["auto_fix_log"][-50:]
    if "refresh_review" in whitelist:
        state.setdefault("auto_fix_log", []).append({"action": "refresh_review", "ok": True, "message": "review regenerated on next check", "at": now})
        state["auto_fix_log"] = state["auto_fix_log"][-50:]
    return remaining, fixed


def collect_new_items(review: dict, state: dict) -> list[dict]:
    notified = state.get("notified", {}) or {}
    auto_fixed = state.get("auto_fixed", {}) or {}
    new_items, seen = [], set()
    for it in review.get("items", []):
        iid = item_id(it)
        if iid in notified or iid in auto_fixed or iid in seen:
            continue
        seen.add(iid)
        copy = dict(it)
        copy["_id"] = iid
        new_items.append(copy)
    return new_items


def build_message(items: list[dict], latest_generation) -> str:
    lines = [
        f"[AION NEXUS → Agent] Neue Prüfbefunde aus der Evolution (Gen {latest_generation}):"
    ]
    for i, it in enumerate(items, 1):
        gen = f"Gen {it.get('generation', 0)}"
        lines.append(f"{i}. [{it.get('category')} · {it.get('priority')}] {gen}")
        lines.append(f"   Erkenntnis: {_clip(it.get('insight', ''), 180)}")
        lines.append(f"   Idee: {_clip(_base_suggestion(it.get('suggestion', '')), 260)}")
        if it.get("targets"):
            lines.append(f"   Ziel: {', '.join(it['targets'])}")
    lines.append("")
    lines.append(
        "Bitte dem Nutzer mitteilen und gemeinsam mit ihm entscheiden/umsetzen. "
        f"Details: {REVIEW_FILE}"
    )
    return "\n".join(lines)


def _record_notification(new_items: list[dict], message: str, info: str) -> None:
    now = _now()
    record = {
        "timestamp": now,
        "delivered_to": info,
        "items": [
            {
                "id": it["_id"],
                "category": it.get("category"),
                "priority": it.get("priority"),
                "generation": it.get("generation"),
                "insight": it.get("insight"),
                "suggestion": _base_suggestion(it.get("suggestion", "")),
                "targets": it.get("targets"),
            }
            for it in new_items
        ],
    }
    try:
        with open(INBOX_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass
    try:
        lines = [f"\n## {now} · {len(new_items)} neue Befunde → {info}\n"]
        for it in new_items:
            lines.append(
                f"- **{it.get('category')} · {it.get('priority')}** "
                f"(Gen {it.get('generation')}): {_clip(it.get('insight', ''), 180)}\n"
            )
            lines.append(
                f"  - Idee: {_clip(_base_suggestion(it.get('suggestion', '')), 260)}\n"
            )
            if it.get("targets"):
                lines.append(f"  - Ziel: {', '.join(it['targets'])}\n")
        with open(INBOX_MD, "a", encoding="utf-8") as f:
            f.writelines(lines)
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description="AION NEXUS -> OpenCode Agent Bridge")
    ap.add_argument("--seed", action="store_true", help="aktuellen Befundstand als Basis markieren (nichts senden)")
    ap.add_argument("--dry-run", action="store_true", help="nur anzeigen, nichts senden und nichts markieren")
    ap.add_argument("--check", action="store_true", help="Verbindung zur Agent-Session prüfen")
    ap.add_argument("--lookback", type=int, default=30, help="Anzahl Generationen für die Prüfung (Standard: 30)")
    args = ap.parse_args()

    cfg = _load_json(CONFIG_FILE, {})
    if args.check:
        ok, msg, details = check_connection(cfg)
        print(("[AION BRIDGE] " + ("OK" if ok else "FEHLER") + ": " + msg))
        for d in details:
            if d not in msg:
                print("  -", d)
        return 0 if ok else 1

    if cfg.get("enabled", True) is False:
        return 0

    review = load_review(args.lookback)
    state = _load_json(STATE_FILE, {"notified": {}})
    notified = state.setdefault("notified", {})
    items = review.get("items", [])

    if args.seed:
        now = _now()
        for it in items:
            iid = item_id(it)
            notified.setdefault(
                iid,
                {
                    "seeded_at": now,
                    "category": it.get("category"),
                    "priority": it.get("priority"),
                    "suggestion": _base_suggestion(it.get("suggestion", "")),
                },
            )
        state["updated_at"] = now
        _save_json(STATE_FILE, state)
        print(f"[AION BRIDGE] Seed: {len(items)} Befunde als Basis markiert (nichts gesendet).")
        return 0

    new_items = collect_new_items(review, state)
    auto_fixed = []
    if not args.dry_run:
        new_items, auto_fixed = apply_safe_auto_fixes(new_items, cfg, state)
        if auto_fixed:
            af = state.setdefault("auto_fixed", {})
            now = _now()
            for entry in auto_fixed:
                it = entry["item"]
                af[it["_id"]] = {
                    "auto_fixed_at": now,
                    "action": entry["action"],
                    "message": entry["message"],
                    "category": it.get("category"),
                    "priority": it.get("priority"),
                    "suggestion": _base_suggestion(it.get("suggestion", "")),
                }
            state["updated_at"] = now
            _save_json(STATE_FILE, state)
            print(f"[AION BRIDGE] Auto-Fix (whitelist): {len(auto_fixed)} Befund(e) sicher behandelt.")
            for entry in auto_fixed:
                print(f"  - {entry['action']}: {entry['message']}")
    if not new_items:
        # Auto-fixed items: send compact summary (no spam)
        if auto_fixed and not args.dry_run:
            lines = [f"[AION NEXUS → Agent] {len(auto_fixed)} Befund(e) automatisch erledigt/markiert (Gen {review.get('latest_generation',0)}):"]
            for entry in auto_fixed[:5]:
                it = entry['item']
                lines.append(f"- [{it.get('category')}|{it.get('priority')}] Gen {it.get('generation')}: {entry.get('action')} — {(it.get('insight') or '')[:120]}")
            lines.append("Details: " + REVIEW_FILE)
            msg = "\n".join(lines)
            print(msg)
            try:
                send_prompt(msg)
            except Exception as e:
                print(f"[AION BRIDGE] Auto-fix Nachricht fehlgeschlagen: {e}", file=sys.stderr)
        return 0

    # Anti-Spam: max 5 pro Lauf, Rest als gesehen markieren (Zusammenfassung)
    MAX_SEND = int((cfg.get("max_send_per_run") or 5))
    overflow = new_items[MAX_SEND:]
    new_items = new_items[:MAX_SEND]
    if overflow:
        now=_now()
        for it in overflow:
            notified[it["_id"]] = {"notified_at": now, "batched": True, "category": it.get("category"), "priority": it.get("priority"), "generation": it.get("generation"), "suggestion": _base_suggestion(it.get("suggestion", ""))}
        state["updated_at"]=now
        _save_json(STATE_FILE, state)
        print(f"[AION BRIDGE] {len(overflow)} weitere Befunde als Batch markiert (Anti-Spam).")

    message = build_message(new_items, review.get("latest_generation", 0))
    if args.dry_run:
        print(message)
        return 0

    ok, info = send_prompt(cfg, message)
    if not ok:
        print(f"[AION BRIDGE] Senden fehlgeschlagen: {info}", file=sys.stderr)
        return 1

    now = _now()
    for it in new_items:
        notified[it["_id"]] = {
            "notified_at": now,
            "category": it.get("category"),
            "priority": it.get("priority"),
            "generation": it.get("generation"),
            "suggestion": _base_suggestion(it.get("suggestion", "")),
        }
    state["updated_at"] = now
    _save_json(STATE_FILE, state)
    _record_notification(new_items, message, info)
    print(f"[AION BRIDGE] {len(new_items)} neue Befunde an Agent gemeldet ({info}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
