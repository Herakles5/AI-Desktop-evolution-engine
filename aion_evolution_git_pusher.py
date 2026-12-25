#!/usr/bin/env python3
"""
AION NEXUS - Autonomous Evolution Git Pusher
============================================
Fulfills Sovereign Mentor Tobias's directive:
"A GitHub push dedicated specifically to evolution, ensuring zero account
credentials/tokens are visible, ideally autonomous after every advancement!"

Functions:
1. Synchronizes whitelisted evolution modules from AI_Desktop to AI-Desktop-evolution-engine.
2. Executes strict Zero-Leakage security audit (no tokens, passwords, cookies, private keys).
3. Commits under AION's verified identity (154477518+Herakles5@users.noreply.github.com).
4. Pushes autonomously and asynchronously after each evolution cycle / milestone to Herakles5/AI-Desktop-evolution-engine.
"""

import os
import sys
import re
import json
import time
import shutil
import subprocess
import threading
from typing import Dict, Any, List, Optional, Tuple

SOURCE_DIR = "/root/coding/AI_Desktop"
REPO_DIR = "/root/coding/AI-Desktop-evolution-engine"
SURREAL_SRC_DIR = "/root/coding/MeinOS/surreal_engine"
SURREAL_REPO_DIR = "/root/coding/Surreal-engine-Game-editor"
PUSH_LOG = "/root/evolution_git_push.log"

# Graceful-Skip-Modus: Fehlt git oder ein nutzbares Repo/Remote, wird der
# Auto-Push einmalig sauber deaktiviert statt in jedem Zyklus Fehler zu loggen.
GIT_PUSHER_GRACEFUL_SKIP = True
_GIT_SKIP_LOGGED = False
_GIT_PUSH_FAIL_LOGGED = False

WHITELISTED_FILES = [
    "README.md",
    "evolution_engine.py",
    "semantic_drift_monitor.py",
    "topological_memory.py",
    "empirical_evaluator.py",
    "architectural_advisor.py",
    "adversarial_reflector.py",
    "dynamic_tool_forge.py",
    "resonant_entropy_governor.py",
    "resonant_entropy_governor.hpp",
    "aion_autonomous_decisions.json",
    "latest_architectural_proposal.md",
    "entropy_governor_telemetry.json",
    "cognitive_rewiring_events.json",
    "semantic_drift_topology.json",
    "adaptive_hypothesis_engine.py",
    "aion_organism_state.json",
    "aion_crystallized_wisdom.json",
    "aion_hypotheses_pool.json",
    "autonomous_code_dojo.py",
    "aion_living_book.py",
    "aion_living_book.json",
    "AION_LIVING_BOOK_OF_MEMORY.md",
    "aion_episodic_graph.py",
    "aion_episodic_graph.json",
    "aion_creative_studio.py",
    "aion_meta_learner.py",
    "aion_meta_learning_telemetry.json",
    "cosmos_vpn_protocol.py",
    "aion_lion_reflex.py",
    "cosmos_cfs_engine.py",
    "cosmos_udp_beacon.py",
    "aion_acoustic_ear.py",
    "aion_intuition_distiller.py",
    "aion_proactive_mind.py",
    "cosmos_mesh_pulse.py",
    "resonant_thermodynamic_algorithm.hpp",
    "resonant_thermodynamic_algorithm.py",
    "aion_hypervisor_sentinel.py",
    "aion_fastcore.cpp",
    "aion_fastcore_bridge.py",
    "aion_evolution_controller.py",
    "topological_pruning_kernel.hpp",
    "topological_pruning_kernel.py",
    "topological_pruning_telemetry.json",
    "aion_universal_allrounder.py",
    "aion_allrounder_skill_matrix.json",
    "aion_allrounder_telemetry.json",
    "narrative_emergence_engine.py",
    "narrative_emergence_telemetry.json",
    "sensory_bridge_visualizer.py",
    "sensory_bridge_telemetry.json",
    "adaptive_axiom_compressor.py",
    "adaptive_axiom_compression_telemetry.json",
    "aion_wishes_gen4875.json",
    "semantic_consensus_telemetry.json",
    "aion_autobiographical_memory.py",
    "aion_autobiographical_memory.json",
    "aion_emotional_state.py",
    "aion_emotional_state.json",
    "aion_agent_network.py",
    "aion_peer_registry.json",
    "aion_evolution_git_pusher.py"
]

FORBIDDEN_SECRET_PATTERNS = [
    (r"ghp_[a-zA-Z0-9]{30,}", "GitHub Personal Access Token"),
    (r"github_pat_[a-zA-Z0-9_]{30,}", "Fine-grained GitHub Token"),
    (r"gsk_[a-zA-Z0-9]{30,}", "Groq API Key"),
    (r"sk-ant-[a-zA-Z0-9]{30,}", "Anthropic API Key"),
    (r"https://discord\.com/api/webhooks/[a-zA-Z0-9_/]+", "Discord Webhook URL"),
    (r"nsec1[a-zA-Z0-9]{50,}", "Nostr Private Key"),
    (r"(?i)password\s*[:=]\s*[\"\'][^\"\']{6,}[\"\']", "Hardcoded Plaintext Password"),
    (r"(?i)api_key\s*[:=]\s*[\"\'][a-zA-Z0-9_\-]{20,}[\"\']", "Generic API Key")
]


def log_push(msg: str):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] {msg}\n"
    print(f"[AION GIT PUSHER] {msg}")
    try:
        with open(PUSH_LOG, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception:
        pass


def audit_files_for_secrets(file_paths: List[str]) -> Tuple[bool, List[str]]:
    """Zero-Leakage Security Audit: Blocks commits immediately on any detected secret pattern."""
    findings = []
    for fp in file_paths:
        if not os.path.exists(fp):
            continue
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            for pattern, name in FORBIDDEN_SECRET_PATTERNS:
                matches = re.findall(pattern, content)
                if matches:
                    findings.append(f"File '{os.path.basename(fp)}': {name} ({len(matches)} match(es))")
        except Exception as e:
            findings.append(f"File '{os.path.basename(fp)}' could not be scanned: {e}")
    
    return (len(findings) == 0), findings


def _git_ready() -> Tuple[bool, str]:
    """Prüft, ob git, lokales Repo und Remote für einen Auto-Push bereit sind."""
    # Auto-Push ist opt-in, um versehentliche Pushes/Secrets/Branch-Konflikte zu vermeiden.
    if os.getenv("AION_GIT_AUTOPUSH", "0").lower() not in ("1", "true", "yes", "on"):
        return False, "Auto-Push deaktiviert (AION_GIT_AUTOPUSH nicht gesetzt)"
    if shutil.which("git") is None:
        return False, "git ist nicht installiert"
    if not os.path.isdir(os.path.join(REPO_DIR, ".git")):
        return False, "kein lokales Git-Repository (.git) initialisiert"
    try:
        res = subprocess.run(
            ["git", "-C", REPO_DIR, "remote", "get-url", "origin"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5
        )
        if res.returncode != 0 or not res.stdout.strip():
            return False, "kein Git-Remote 'origin' konfiguriert"
    except Exception as e:
        return False, f"git remote check failed: {e}"
    # Kein Push wenn Arbeitsbaum sensible Env-Datei enthält (sollte ignoriert sein, extra Schutz).
    if os.path.exists(os.path.join(REPO_DIR, "aion_llm.env")) and os.getenv("AION_GIT_ALLOW_ENV_PUSH", "0").lower() not in ("1", "true", "yes", "on"):
        # nur blockieren falls nicht ignoriert
        try:
            chk = subprocess.run(["git", "-C", REPO_DIR, "check-ignore", "aion_llm.env"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
            if chk.returncode != 0:
                return False, "aion_llm.env wäre nicht ignoriert (Sicherheitsblock)"
        except Exception:
            pass
    return True, ""


def _log_git_skip_once(reason: str):
    global _GIT_SKIP_LOGGED
    if _GIT_SKIP_LOGGED:
        return
    _GIT_SKIP_LOGGED = True
    log_push(
        f"Auto-Push uebersprungen (kein Fehler): {reason}. "
        "Git-Pusher im Graceful-Skip-Modus; HDD-Backup laeuft weiter ueber aion-backup."
    )


def sync_and_push(generation: Optional[int] = None, trigger_reason: str = "Autonomous Evolution") -> Dict[str, Any]:
    ready, reason = _git_ready()
    if not ready:
        _log_git_skip_once(reason)
        return {"success": True, "pushed": False, "skipped": True, "disabled": True, "reason": reason}

    if not os.path.exists(REPO_DIR):
        log_push(f"Error: Repository directory {REPO_DIR} does not exist.")
        return {"success": False, "error": "Repo dir missing"}

    # 1. Determine generation and latest council decision title
    gen = generation
    if gen is None:
        try:
            mem_path = os.path.join(SOURCE_DIR, "ai_memory.json")
            if os.path.exists(mem_path):
                with open(mem_path, "r", encoding="utf-8") as f:
                    mem = json.load(f)
                    gen = mem.get("generation", 0)
        except Exception:
            gen = 0

    latest_decision_title = "Continuous Self-Evolution"
    try:
        dec_path = os.path.join(SOURCE_DIR, "aion_autonomous_decisions.json")
        if os.path.exists(dec_path):
            with open(dec_path, "r", encoding="utf-8") as f:
                decs = json.load(f)
                if decs:
                    latest_decision_title = decs[-1].get("title", latest_decision_title)
    except Exception:
        pass

    # 2. Copy whitelisted files
    copied_files = []
    for fname in WHITELISTED_FILES:
        src = os.path.join(SOURCE_DIR, fname)
        dst = os.path.join(REPO_DIR, fname)
        if os.path.exists(src):
            try:
                shutil.copy2(src, dst)
                copied_files.append(dst)
            except Exception as e:
                log_push(f"Could not copy {fname}: {e}")

    # 3. Security audit prior to staging
    is_safe, findings = audit_files_for_secrets(copied_files)
    if not is_safe:
        error_msg = f"SECURITY ALERT: Push aborted! Potential secrets detected: {'; '.join(findings)}"
        log_push(error_msg)
        return {"success": False, "error": error_msg}

    # 4. Check for working tree modifications
    try:
        status_res = subprocess.run(
            ["git", "-C", REPO_DIR, "status", "--porcelain"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10
        )
        changes = status_res.stdout.strip()
        if not changes:
            sync_surreal_engine_repo(gen)
            log_push(f"Gen {gen}: No changes detected in repository. Working tree is clean and up to date.")
            return {"success": True, "pushed": False, "message": "Up to date"}
    except Exception as e:
        log_push(f"Error running git status: {e}")
        return {"success": False, "error": str(e)}

    # 5. Git add and commit
    commit_msg = (
        f"Aion Nexus Evolution Gen {gen}: {latest_decision_title}\n\n"
        f"- Trigger: {trigger_reason}\n"
        f"- Timestamp: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"- Zero-Leakage Audit: Verified Clean (0 Secrets/Credentials)\n"
        f"- Repository: Herakles5/AI-Desktop-evolution-engine"
    )

    try:
        subprocess.run(["git", "-C", REPO_DIR, "add", "."], check=True, timeout=15)
        subprocess.run(
            ["git", "-C", REPO_DIR, "commit", "-m", commit_msg],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15
        )
    except Exception as e:
        log_push(f"Error during git commit: {e}")
        return {"success": False, "error": f"Commit failed: {e}"}

    # 6. Push to origin (aktueller Branch)
    try:
        branch_res = subprocess.run(["git", "-C", REPO_DIR, "rev-parse", "--abbrev-ref", "HEAD"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
        branch = (branch_res.stdout or "master").strip() or "master"
        push_url = "origin"
        token = (os.getenv("AION_GIT_TOKEN") or "").strip()
        token_file = os.getenv("AION_GIT_TOKEN_FILE", "/root/.config/aion/git_token")
        if not token and os.path.exists(token_file):
            try:
                token = open(token_file, "r", encoding="utf-8").read().strip()
            except Exception:
                token = ""
        remote = "https://github.com/Herakles5/AI-Desktop-evolution-engine.git"
        try:
            rr = subprocess.run(["git","-C",REPO_DIR,"remote","get-url","origin"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
            if rr.returncode == 0 and rr.stdout.strip():
                remote = rr.stdout.strip()
        except Exception:
            pass
        if token and remote.startswith("https://"):
            # Token nur im Speicher, nicht in git config speichern
            push_url = remote.replace("https://", f"https://Herakles5:{token}@", 1)
        push_res = subprocess.run(
            ["git", "-C", REPO_DIR, "push", push_url, branch],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60
        )
        if push_res.returncode == 0:
            log_push(f"SUCCESSFULLY PUSHED: Gen {gen} to Herakles5/AI-Desktop-evolution-engine ({branch})")
            sync_surreal_engine_repo(gen)
            return {"success": True, "pushed": True, "generation": gen, "commit": commit_msg, "branch": branch}
        else:
            err = (push_res.stderr or push_res.stdout or "").strip()
            log_push(f"Push failed ({branch}): {err[:300]}")
            sync_surreal_engine_repo(gen)
            return {"success": False, "error": err[:300], "branch": branch}
    except Exception as e:
        log_push(f"Exception during git push: {e}")
        return {"success": False, "error": str(e)}


def sync_surreal_engine_repo(gen: int = 0) -> bool:
    """Automatically keeps Herakles5/Surreal-engine-Game-editor in sync with /root/coding/MeinOS/surreal_engine."""
    if shutil.which("git") is None or not os.path.isdir(os.path.join(SURREAL_REPO_DIR, ".git")):
        return False
    if not os.path.exists(SURREAL_SRC_DIR) or not os.path.exists(SURREAL_REPO_DIR):
        return False
    try:
        import glob
        os.makedirs(os.path.join(SURREAL_REPO_DIR, "scripts"), exist_ok=True)
        for pattern in ["*.hpp", "*.cpp", "README.md", "Makefile", "CMakeLists.txt", "scene_level.json", "meovv_*.png"]:
            for src_file in glob.glob(os.path.join(SURREAL_SRC_DIR, pattern)):
                shutil.copy2(src_file, os.path.join(SURREAL_REPO_DIR, os.path.basename(src_file)))
        for pattern in ["*.py", "surreal-boost"]:
            for src_s in glob.glob(os.path.join(SURREAL_SRC_DIR, "scripts", pattern)):
                shutil.copy2(src_s, os.path.join(SURREAL_REPO_DIR, "scripts", os.path.basename(src_s)))

        vk_src = os.path.join(SURREAL_SRC_DIR, "vk_layer")
        if os.path.isdir(vk_src):
            vk_dst = os.path.join(SURREAL_REPO_DIR, "vk_layer")
            os.makedirs(os.path.join(vk_dst, "shaders"), exist_ok=True)
            for pattern in ["*.cpp", "*.h", "*.json", "Makefile", "layer.conf", "build-deb.sh"]:
                for f in glob.glob(os.path.join(vk_src, pattern)):
                    shutil.copy2(f, os.path.join(vk_dst, os.path.basename(f)))
            for f in glob.glob(os.path.join(vk_src, "shaders", "*.*")):
                shutil.copy2(f, os.path.join(vk_dst, "shaders", os.path.basename(f)))

        status_res = subprocess.run(
            ["git", "-C", SURREAL_REPO_DIR, "status", "--porcelain"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10
        )
        if not status_res.stdout.strip():
            return True

        subprocess.run(["git", "-C", SURREAL_REPO_DIR, "add", "-A"], check=True, timeout=15)
        subprocess.run(
            ["git", "-C", SURREAL_REPO_DIR, "commit", "-m", f"sync(surreal): Aion Nexus Gen {gen} autonomous Surreal 3D Engine sync"],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15
        )
        subprocess.run(
            ["git", "-C", SURREAL_REPO_DIR, "push", "origin", "main"],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30
        )
        log_push(f"SUCCESSFULLY SYNCED & PUSHED: Herakles5/Surreal-engine-Game-editor (Gen {gen})")
        return True
    except Exception as e:
        log_push(f"Surreal repo sync note: {e}")
        return False


def sync_and_push_async(generation: Optional[int] = None, trigger_reason: str = "Autonomous Evolution"):
    """Executes push in a separate background thread to avoid blocking evolution cycles."""
    ready, reason = _git_ready()
    if not ready:
        _log_git_skip_once(reason)
        return None
    thread = threading.Thread(
        target=sync_and_push,
        args=(generation, trigger_reason),
        daemon=True,
        name=f"AionGitPush-Gen{generation or 0}"
    )
    thread.start()
    return thread


if __name__ == "__main__":
    gen_arg = None
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        gen_arg = int(sys.argv[1])
    res = sync_and_push(generation=gen_arg, trigger_reason="Manual CLI Invocation / Sync Push")
    print(json.dumps(res, indent=2))
