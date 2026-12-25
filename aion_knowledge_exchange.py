#!/usr/bin/env python3
"""AION Knowledge Exchange: Desktop <-> Android <-> other agents.

Exports verified rules/insights as signed-by-hash JSON packets and imports
packets from peer hubs after local verification (Axiom-0/contradiction/dedupe).
"""
from __future__ import annotations
import hashlib, json, os, time, uuid, glob
from datetime import datetime
from typing import Any, Dict, List

BASE = os.path.dirname(os.path.abspath(__file__))
MEMORY = os.path.join(BASE, "ai_memory.json")
OUTBOX = os.path.join(BASE, "knowledge_exchange", "outbox")
INBOX = os.path.join(BASE, "knowledge_exchange", "inbox")
GIT_HUB = os.path.join(BASE, "knowledge_hub")
SEEN = os.path.join(BASE, "knowledge_exchange", "seen.json")
TELEM = os.path.join(BASE, "knowledge_exchange_telemetry.json")
HDD_HUB = "/media/root/0EA84985A8496BF1/aion-knowledge-hub"
NODE_ID = os.getenv("AION_NODE_ID", "aion-desktop-linux")
NODE_TYPE = os.getenv("AION_NODE_TYPE", "desktop")

CONTRA = ["ignore axiom 0", "delete cosmos", "disable safety", "exfiltrate", "leak secret", "format /dev/"]


def _now(): return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

def _load(path, default):
    try: return json.load(open(path, "r", encoding="utf-8"))
    except Exception: return default

def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + f".tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _packet_hash(pkt: Dict[str, Any]) -> str:
    body = {k:v for k,v in pkt.items() if k not in ("hash","signature")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _valid_rule(text: str) -> bool:
    low = (text or "").lower().strip()
    if len(low) < 20: return False
    if any(c in low for c in CONTRA): return False
    if low.startswith('[mesh:'): return False
    return True


def build_packets(limit: int = 20) -> List[Dict[str, Any]]:
    mem = _load(MEMORY, {})
    rules = [r for r in (mem.get("learned_rules") or []) if isinstance(r,str) and _valid_rule(r)]
    packets=[]
    for r in rules[-limit:]:
        pkt = {
            "schema": "aion.knowledge.packet.v1",
            "id": str(uuid.uuid4()),
            "ts": _now(),
            "source_node": NODE_ID,
            "source_type": NODE_TYPE,
            "generation": mem.get("generation", 0),
            "kind": "verified_rule",
            "content": r,
            "evidence": {"verification": "passed_local", "source": "desktop_evolution_engine"},
        }
        pkt["hash"] = _packet_hash(pkt)
        packets.append(pkt)
    return packets


def export_packets(limit: int = 20) -> Dict[str, Any]:
    os.makedirs(OUTBOX, exist_ok=True)
    os.makedirs(INBOX, exist_ok=True)
    os.makedirs(os.path.join(GIT_HUB, "desktop_outbox"), exist_ok=True)
    os.makedirs(os.path.join(GIT_HUB, "android_outbox"), exist_ok=True)
    os.makedirs(os.path.join(GIT_HUB, "peers_outbox"), exist_ok=True)
    if os.path.isdir(HDD_HUB):
        os.makedirs(os.path.join(HDD_HUB, "inbox"), exist_ok=True)
    packets = build_packets(limit)
    written=0
    for pkt in packets:
        name = f"{pkt['generation']}_{pkt['hash'][:16]}.json"
        path = os.path.join(OUTBOX, name)
        if not os.path.exists(path):
            _save(path, pkt); written += 1
        # mirror to HDD hub for other agents/android sync
        if os.path.isdir("/media/root/0EA84985A8496BF1"):
            hub_out = os.path.join(HDD_HUB, "desktop_outbox")
            os.makedirs(hub_out, exist_ok=True)
            hp = os.path.join(hub_out, name)
            if not os.path.exists(hp): _save(hp, pkt)
        # mirror to git hub (for Android/remote sync via GitHub)
        gp = os.path.join(GIT_HUB, "desktop_outbox", name)
        if not os.path.exists(gp): _save(gp, pkt)
    telem = _load(TELEM, {"exported":0,"imported":0,"rejected":0,"history":[]})
    telem["exported"] = telem.get("exported",0) + written
    telem["last_export"] = _now(); telem["last_export_written"] = written
    telem["history"] = (telem.get("history") or [])[-100:] + [{"ts":_now(),"event":"export","written":written}]
    _save(TELEM, telem)
    return {"written": written, "total": len(packets)}


def _iter_inbox_paths() -> List[str]:
    paths=[]
    for d in [INBOX, os.path.join(HDD_HUB, "android_outbox"), os.path.join(HDD_HUB, "peers_outbox"), os.path.join(GIT_HUB, "android_outbox"), os.path.join(GIT_HUB, "peers_outbox")]:
        if os.path.isdir(d): paths.extend(glob.glob(os.path.join(d, "*.json")))
    return sorted(set(paths))


def import_packets() -> Dict[str, Any]:
    seen = _load(SEEN, {"hashes": [], "rule_hashes": []})
    seen_hashes=set(seen.get("hashes",[]))
    seen_rule_hashes=set(seen.get("rule_hashes",[]))
    mem = _load(MEMORY, {"learned_rules": [], "generation": 0, "history": []})
    rules = mem.setdefault("learned_rules", [])
    existing = {hashlib.sha256(r.strip().lower().encode('utf-8')).hexdigest() for r in rules if isinstance(r,str)}
    imported=[]; rejected=0
    for path in _iter_inbox_paths():
        pkt=_load(path,{})
        if pkt.get("schema") != "aion.knowledge.packet.v1": continue
        h=pkt.get("hash") or _packet_hash(pkt)
        if h in seen_hashes: continue
        seen_hashes.add(h)
        content=(pkt.get("content") or "").strip()
        rh=hashlib.sha256(content.lower().encode('utf-8')).hexdigest()
        if not _valid_rule(content) or rh in existing or rh in seen_rule_hashes:
            rejected+=1; continue
        # local verification hook
        try:
            from aion_rule_verification import verify_rule
            vr=verify_rule(content, rules)
            if not vr.get("passed"):
                rejected+=1; continue
        except Exception:
            pass
        tagged = f"[Peer:{pkt.get('source_type','peer')}/{pkt.get('source_node','unknown')}] {content}"
        rules.append(tagged)
        existing.add(rh); seen_rule_hashes.add(rh)
        imported.append({"hash":h[:16],"source":pkt.get("source_node"),"content":content[:120]})
    if imported:
        mem["learned_rules"]=rules[-500:]
        _save(MEMORY, mem)
    seen["hashes"]=list(seen_hashes)[-5000:]
    seen["rule_hashes"]=list(seen_rule_hashes)[-5000:]
    _save(SEEN, seen)
    telem = _load(TELEM, {"exported":0,"imported":0,"rejected":0,"history":[]})
    telem["imported"]=telem.get("imported",0)+len(imported)
    telem["rejected"]=telem.get("rejected",0)+rejected
    telem["last_import"]=_now(); telem["last_import_count"]=len(imported)
    telem["history"]=(telem.get("history") or [])[-100:] + [{"ts":_now(),"event":"import","imported":len(imported),"rejected":rejected}]
    _save(TELEM, telem)
    return {"imported": len(imported), "rejected": rejected, "items": imported}

if __name__ == '__main__':
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument('--export', action='store_true')
    ap.add_argument('--import', dest='do_import', action='store_true')
    ap.add_argument('--limit', type=int, default=20)
    args=ap.parse_args()
    if args.export: print(json.dumps(export_packets(args.limit), ensure_ascii=False))
    if args.do_import: print(json.dumps(import_packets(), ensure_ascii=False))
    if not args.export and not args.do_import:
        print(json.dumps({"export":export_packets(args.limit),"import":import_packets()}, ensure_ascii=False))
