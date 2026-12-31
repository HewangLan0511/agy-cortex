#!/usr/bin/env python3
"""Automated end-to-end test suite for Agy Cortex (agy-cortex v4.0, stdlib unittest only)."""

from __future__ import annotations

from contextlib import closing
import datetime
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"


def run_script(
    script: str,
    args: list[str] | None = None,
    *,
    stdin_obj: dict | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPTS_DIR / script), *(args or [])]
    return subprocess.run(
        cmd,
        input=json.dumps(stdin_obj) if stdin_obj is not None else None,
        text=True,
        capture_output=True,
        env=env,
        cwd=str(REPO_ROOT),
        check=check,
    )


class TestAgyCortexV4(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        self.vault = self.tmp / "vault"
        self.env = dict(os.environ, AGY_CORTEX_VAULT=str(self.vault))
        self.env.pop("NIGHT_INDEX_VAULT", None)
        self.env.pop("AGY_MEMORY_VAULT", None)
        self.env.pop("AGY_CORTEX_DISPOSABLE_SENTINEL", None)
        self.env.pop("NIGHT_INDEX_DISPOSABLE_SENTINEL", None)
        self.env.pop("AGY_DISPOSABLE_SENTINEL", None)
        run_script("memory_tool.py", ["init"], env=self.env)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_manifests_valid_json(self) -> None:
        plugin = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))
        hooks = json.loads((REPO_ROOT / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["name"], "agy-cortex")
        self.assertEqual(plugin["displayName"], "Agy Cortex")
        self.assertEqual(plugin["version"], "4.0.0")
        self.assertIn("SessionStart", hooks["agy-cortex"])
        self.assertIn("PreInvocation", hooks["agy-cortex"])
        self.assertIn("Stop", hooks["agy-cortex"])
        self.assertTrue((REPO_ROOT / "skills" / "agy-cortex" / "SKILL.md").is_file())
        self.assertTrue((REPO_ROOT / "references" / "rule-self-audit.md").is_file())
        self.assertTrue((REPO_ROOT / "templates" / "GEMINI.tier0.example.md").is_file())
        self.assertTrue((REPO_ROOT / "templates" / "skills-index.example.md").is_file())

        # Anti-rigidity Tier 0 baseline must contain [LOCK] and [CORE] without mechanical retry caps
        tier0 = (REPO_ROOT / "templates" / "GEMINI.tier0.example.md").read_text(encoding="utf-8")
        self.assertIn("[LOCK]", tier0)
        self.assertIn("[CORE]", tier0)
        self.assertNotIn("2 consecutive stalls", tier0)

        # Separated weekly automations: memory review writes vault (no GEMINI.md), rule review is strictly read-only
        mem_weekly = json.loads(
            (REPO_ROOT / "templates" / "weekly-memory-review-sidecar.example.json").read_text(encoding="utf-8")
        )
        mem_grants = mem_weekly["agent_permissions"]["access_grants"]
        self.assertFalse(any("GEMINI.md" in g for g in mem_grants))

        audit_weekly = json.loads(
            (REPO_ROOT / "templates" / "weekly-rule-audit-sidecar.example.json").read_text(encoding="utf-8")
        )
        audit_grants = audit_weekly["agent_permissions"]["access_grants"]
        self.assertTrue(any("read_file" in g and "GEMINI.md" in g for g in audit_grants))
        self.assertTrue(any("read_file" in g and "rule-self-audit.md" in g for g in audit_grants))
        self.assertTrue(any("read_file" in g and "04-Daily" in g for g in audit_grants))
        self.assertFalse(any(g.startswith("write_file") or g.startswith("edit_file") or g.startswith("command(") for g in audit_grants))

    def test_session_start_dual_card_working_memory_and_subagent(self) -> None:
        # Seed a recent sharded inbox entry from another window
        today = datetime.date.today().isoformat()
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        shard_dir = self.vault / "98-Inbox" / today
        shard_dir.mkdir(parents=True, exist_ok=True)
        (shard_dir / "other123.jsonl").write_text(
            json.dumps({"ts": now_iso, "conv": "other123", "ws": "/proj/alpha", "step": 1, "role": "user", "text": "Refactored cache layer"}) + "\n"
            + json.dumps({"ts": now_iso, "conv": "other123", "ws": "/proj/alpha", "step": 2, "role": "assistant", "text": "All cache tests passing"}) + "\n",
            encoding="utf-8",
        )

        r_main = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "c1", "isSubagent": False}, env=self.env).stdout
        )
        self.assertIn("injectSteps", r_main)
        msg = r_main["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Core & Radar Loaded", msg)
        self.assertIn("Locked Core Card", msg)
        self.assertIn("Active Project Radar", msg)
        self.assertIn("Working Memory", msg)
        self.assertIn("Refactored cache layer", msg)

        r_sub = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "c2", "isSubagent": True}, env=self.env).stdout
        )
        self.assertEqual(r_sub, {})

    def test_legacy_impressions_fallback(self) -> None:
        (self.vault / "00-Core.md").unlink(missing_ok=True)
        (self.vault / "00-Radar.md").unlink(missing_ok=True)
        (self.vault / "00-Impressions.md").write_text("# Legacy Impressions\n- Legacy item\n", encoding="utf-8")

        r_main = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "leg1", "isSubagent": False}, env=self.env).stdout
        )
        msg = r_main["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Legacy Impressions", msg)

    def test_pre_invocation_fast_path_alias_flashback_delta_sync_and_compact(self) -> None:
        (self.vault / "02-Projects" / "quantum-router.md").write_text(
            "---\ntitle: Quantum Router (quantum-router)\naliases: [edge-gw, qrouter]\ntags: [project, networking]\n---\n\n# Quantum Router\nCustom edge proxy router.\n",
            encoding="utf-8",
        )
        (self.vault / "03-Decisions" / "README.md").write_text(
            "---\ntitle: Decisions\n---\n\n- **2026-10-01 | Redis Cluster Timeout Policy**: Keep connect timeout under 200ms.\n",
            encoding="utf-8",
        )
        transcript = self.tmp / "transcript.jsonl"
        transcript.write_text(
            json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "<USER_REQUEST>hi</USER_REQUEST>"}) + "\n",
            encoding="utf-8",
        )

        # Initialize runtime via SessionStart
        run_script("session_start.py", stdin_obj={"conversationId": "c1", "isSubagent": False}, env=self.env)

        # Steady-state invocationNum > 0 -> 0 injection
        r_loop = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "c1", "invocationNum": 1, "lastUserInput": "edge-gw"},
                env=self.env,
            ).stdout
        )
        self.assertEqual(r_loop, {})

        # Fresh user input triggers single-shot flashback via colloquial alias + decision keyword
        r_fb = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={
                    "conversationId": "c1",
                    "invocationNum": 0,
                    "isSubagent": False,
                    "lastUserInput": "Let's debug edge-gw and Redis timeout",
                    "transcriptPath": str(transcript),
                },
                env=self.env,
            ).stdout
        )
        msg = r_fb["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Direct Recall", msg)
        self.assertIn("Quantum Router", msg)
        self.assertIn("Redis", msg)

        # Second mention in same conversation is deduplicated -> {}
        r_dup = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={
                    "conversationId": "c1",
                    "invocationNum": 0,
                    "isSubagent": False,
                    "lastUserInput": "Check edge-gw and Redis again",
                    "transcriptPath": str(transcript),
                },
                env=self.env,
            ).stdout
        )
        self.assertEqual(r_dup, {})

        # Parallel window writes new shard -> live delta sync on next turn
        today = datetime.date.today().isoformat()
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        shard_dir = self.vault / "98-Inbox" / today
        shard_dir.mkdir(parents=True, exist_ok=True)
        time.sleep(0.05)
        (shard_dir / "peer9999.jsonl").write_text(
            json.dumps({"ts": now_iso, "conv": "peer9999", "ws": "/proj/beta", "step": 1, "role": "user", "text": "Finished DB migration"}) + "\n",
            encoding="utf-8",
        )
        # Also seed a current-session user turn in inbox for /compact recovery
        (shard_dir / "c1.jsonl").write_text(
            json.dumps({"ts": now_iso, "conv": "c1", "ws": "/proj/main", "step": 5, "role": "user", "text": "Keep retry backoff capped at 3s"}) + "\n",
            encoding="utf-8",
        )

        r_delta = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={
                    "conversationId": "c1",
                    "invocationNum": 0,
                    "isSubagent": False,
                    "lastUserInput": "What else happened?",
                    "transcriptPath": str(transcript),
                },
                env=self.env,
            ).stdout
        )
        delta_msg = r_delta["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Live Cross-Session Delta Sync", delta_msg)
        self.assertIn("Finished DB migration", delta_msg)

        # /compact checkpoint re-anchors dual cards + recovers current-session user turns
        with transcript.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"step_index": 30, "type": "CHECKPOINT", "source": "SYSTEM"}) + "\n")
        r_cmp = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={
                    "conversationId": "c1",
                    "invocationNum": 0,
                    "isSubagent": False,
                    "lastUserInput": "Continue",
                    "transcriptPath": str(transcript),
                },
                env=self.env,
            ).stdout
        )
        cmp_msg = r_cmp["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Re-anchored After /compact", cmp_msg)
        self.assertIn("Keep retry backoff capped at 3s", cmp_msg)

    def test_stop_capture_sharded_inbox_and_dump_clear(self) -> None:
        transcript = self.tmp / "t_stop.jsonl"
        transcript.write_text(
            json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "<USER_REQUEST>Build API</USER_REQUEST>", "created_at": "2026-10-01T10:00:00Z"}) + "\n"
            + json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "content": "Done!", "created_at": "2026-10-01T10:00:05Z"}) + "\n",
            encoding="utf-8",
        )
        run_script("stop_capture.py", stdin_obj={"conversationId": "sub1", "isSubagent": True, "transcriptPath": str(transcript)}, env=self.env)
        today = datetime.date.today().isoformat()
        self.assertFalse((self.vault / "98-Inbox" / today).exists())

        run_script("stop_capture.py", stdin_obj={"conversationId": "main1234abcd", "isSubagent": False, "transcriptPath": str(transcript)}, env=self.env)
        shard_file = self.vault / "98-Inbox" / today / "main1234.jsonl"
        self.assertTrue(shard_file.is_file())
        self.assertEqual(len(shard_file.read_text(encoding="utf-8").splitlines()), 2)
        rt = json.loads((self.vault / "98-Inbox" / "runtime" / "main1234abcd.json").read_text(encoding="utf-8"))
        self.assertEqual(rt["stop_last_step"], 2)

        dump_out = run_script("memory_tool.py", ["inbox-dump"], env=self.env).stdout
        self.assertIn("INBOX_ENTRIES: 2", dump_out)
        self.assertIn("Build API", dump_out)

        clear_out = run_script("memory_tool.py", ["inbox-clear"], env=self.env).stdout
        self.assertIn("CLEARED 1 inbox file(s)", clear_out)
        self.assertFalse(shard_file.exists())

    def test_build_radar_and_core_check(self) -> None:
        for i in range(1, 7):
            day = f"2026-12-0{i}"
            (self.vault / "02-Projects" / f"proj-{i}.md").write_text(
                f"---\ntitle: Project {i}\nstatus: active\nlast_touched: {day}\nsummary: Summary for project {i}\n---\n\nBody {i}.\n",
                encoding="utf-8",
            )
        out = run_script("memory_tool.py", ["build-radar", "--top", "5"], env=self.env).stdout
        self.assertIn("shown=5 total=6 shelved=1", out)
        radar_txt = (self.vault / "00-Radar.md").read_text(encoding="utf-8")
        self.assertIn("Project 6", radar_txt)
        self.assertNotIn("Project 1", radar_txt)
        self.assertIn("1 additional project(s)", radar_txt)

        cc_ok = run_script("memory_tool.py", ["core-check"], env=self.env)
        self.assertEqual(cc_ok.returncode, 0)
        self.assertIn("state=OK", cc_ok.stdout)

        (self.vault / "00-Core.md").write_text("x" * 850, encoding="utf-8")
        cc_over = run_script("memory_tool.py", ["core-check"], env=self.env, check=False)
        self.assertEqual(cc_over.returncode, 2)
        self.assertIn("OVER_LIMIT", cc_over.stdout)

    def test_candidate_lifecycle_and_gc(self) -> None:
        # Day 1, session 1 -> observing
        r1 = run_script(
            "memory_tool.py",
            [
                "candidate-record",
                "--id", "eng-uv",
                "--category", "engineering",
                "--scope", "global",
                "--action", "add",
                "--rule", "Use uv for Python dependencies",
                "--evidence", "always use uv",
                "--session", "s1",
                "--date", "2026-12-01",
            ],
            env=self.env,
        ).stdout
        self.assertIn("CREATED: id=eng-uv status=observing", r1)

        # Same day, different session -> still observing (must cross days!)
        r2 = run_script(
            "memory_tool.py",
            [
                "candidate-record",
                "--id", "eng-uv",
                "--category", "engineering",
                "--rule", "Use uv for Python dependencies",
                "--session", "s2",
                "--date", "2026-12-01",
            ],
            env=self.env,
        ).stdout
        self.assertIn("UPDATED: id=eng-uv status=observing days=1 sessions=2", r2)

        # Next day, new session -> promoted to ready
        r3 = run_script(
            "memory_tool.py",
            [
                "candidate-record",
                "--id", "eng-uv",
                "--category", "engineering",
                "--rule", "Use uv for Python dependencies",
                "--session", "s3",
                "--date", "2026-12-02",
            ],
            env=self.env,
        ).stdout
        self.assertIn("PROMOTED_TO_READY: id=eng-uv status=ready days=2 sessions=3", r3)
        self.assertTrue((self.vault / "01-Profile" / "core-candidates.md").is_file())

        # SessionStart surfaces ready candidate hint
        ss = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "c_hint", "isSubagent": False}, env=self.env).stdout
        )
        self.assertIn("eng-uv", ss["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Snooze hides it
        run_script(
            "memory_tool.py",
            ["candidate-decide", "--id", "eng-uv", "--decision", "snooze", "--days", "7"],
            env=self.env,
        )
        ss2 = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "c_hint2", "isSubagent": False}, env=self.env).stdout
        )
        self.assertNotIn("eng-uv", ss2["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Dismiss enforces cooldown
        run_script(
            "memory_tool.py",
            ["candidate-decide", "--id", "eng-uv", "--decision", "dismiss", "--date", "2026-12-03", "--days", "60"],
            env=self.env,
        )
        r_cool = run_script(
            "memory_tool.py",
            [
                "candidate-record",
                "--id", "eng-uv",
                "--rule", "Use uv for Python dependencies",
                "--session", "s4",
                "--date", "2026-12-10",
            ],
            env=self.env,
        ).stdout
        self.assertIn("SKIPPED_DISMISSED_COOLDOWN", r_cool)

        # Stale single-hit observation expires on GC
        run_script(
            "memory_tool.py",
            [
                "candidate-record",
                "--id", "stale-1",
                "--rule", "One-off remark",
                "--session", "s9",
                "--date", "2026-11-01",
            ],
            env=self.env,
        )
        gc_out = run_script("memory_tool.py", ["candidate-gc", "--date", "2026-12-10"], env=self.env).stdout
        self.assertIn("removed_observing=1", gc_out)

    def test_decay_revive_and_backup(self) -> None:
        old_date = (datetime.date.today() - datetime.timedelta(days=120)).isoformat()
        stale = self.vault / "02-Projects" / "old-demo.md"
        stale.write_text(
            f"---\ntitle: Old Demo\ncategory: project\nweight: 2.0\nlast_touched: {old_date}\ncapability: Demo CLI\n---\n\nOld project.\n",
            encoding="utf-8",
        )
        dry_out = run_script("memory_tool.py", ["decay"], env=self.env).stdout
        self.assertIn("must NOT be archived automatically", dry_out)
        self.assertTrue(stale.exists())

        out = run_script("memory_tool.py", ["decay", "--apply"], env=self.env).stdout
        self.assertIn("MOVED to 99-Archive", out)
        self.assertFalse(stale.exists())
        self.assertTrue((self.vault / "99-Archive" / "old-demo.md").exists())

        # Touch twice -> auto-revive back to 02-Projects/
        run_script("memory_tool.py", ["touch", "99-Archive/old-demo.md"], env=self.env)
        out2 = run_script("memory_tool.py", ["touch", "99-Archive/old-demo.md"], env=self.env).stdout
        self.assertIn("REVIVED", out2)
        self.assertTrue(stale.exists())

        # Pack backup
        out_dir = self.tmp / "backups"
        zpath = Path(run_script("memory_tool.py", ["pack-backup", "--out-dir", str(out_dir)], env=self.env).stdout.strip())
        self.assertTrue(zpath.is_file())
        with zipfile.ZipFile(zpath) as zf:
            names = zf.namelist()
            self.assertIn("_persona/RESTORE.md", names)
            self.assertIn("00-Core.md", names)
            self.assertIn("00-Radar.md", names)

    def test_v21_until_expiry_fail_open_and_1hop_association(self) -> None:
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

        (self.vault / "02-Projects" / "temp-expired.md").write_text(
            f"---\ntitle: Expired Sprint\naliases: [expired-alias]\nuntil: {yesterday}\nlast_touched: {yesterday}\n---\n\nOld temporary sprint.\n",
            encoding="utf-8",
        )
        (self.vault / "02-Projects" / "temp-active.md").write_text(
            f"---\ntitle: Active Sprint\naliases: [active-alias]\nuntil: {tomorrow}\nlast_touched: {tomorrow}\n---\n\nCurrent temporary sprint.\n",
            encoding="utf-8",
        )
        (self.vault / "03-Decisions" / "README.md").write_text(
            f"---\ntitle: Decisions\n---\n\n"
            f"- **2026-12-01 | Temporary Bypass Token**: Use canary bypass. [until:{yesterday}]\n"
            f"- **2026-12-10 | Active Canary Rule**: Keep canary live. [until:{tomorrow}]\n",
            encoding="utf-8",
        )

        # Ensure no local model is picked up in CI / clean user machine
        clean_env = dict(self.env, AGY_CORTEX_EMBED_MODEL_DIR=str(self.tmp / "no-model"))

        # build-radar skips expired project and succeeds without a model
        radar_out = run_script("memory_tool.py", ["build-radar", "--top", "5"], env=clean_env).stdout
        self.assertIn("RADAR_BUILT", radar_out)
        radar_txt = (self.vault / "00-Radar.md").read_text(encoding="utf-8")
        self.assertIn("Active Sprint", radar_txt)
        self.assertNotIn("Expired Sprint", radar_txt)

        # index-status & index-build degrade cleanly when no model is configured
        st = json.loads(run_script("memory_tool.py", ["index-status"], env=clean_env).stdout)
        self.assertFalse(st["model_available"])
        idx_res = run_script("memory_tool.py", ["index-build"], env=clean_env, check=False)
        self.assertNotEqual(idx_res.returncode, 0)
        self.assertIn("model_not_configured", idx_res.stdout)

        # recall gracefully falls back to keyword search without a model
        rec_out = run_script("memory_tool.py", ["recall", "Active Sprint"], env=clean_env).stdout
        self.assertIn("Active Sprint", rec_out)

        # PreInvocation skips expired notes/decisions and surfaces active ones
        r_exp = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "u1", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check expired-alias and Bypass Token"},
                env=clean_env,
            ).stdout
        )
        self.assertEqual(r_exp, {})

        # Seed a pure-SQLite derived association cache (no ONNX needed) to verify 1-hop neighbor
        idx_db = self.vault / "98-Inbox" / "runtime" / "semantic_index.sqlite"
        idx_db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(idx_db)) as db:
            with db:
                db.executescript(
                    """
                    CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
                    CREATE TABLE docs (
                        entry_id TEXT PRIMARY KEY, rel_path TEXT NOT NULL, kind TEXT NOT NULL,
                        title TEXT NOT NULL, summary TEXT NOT NULL, snippet TEXT NOT NULL,
                        aliases_json TEXT NOT NULL, tags_json TEXT NOT NULL, links_json TEXT NOT NULL,
                        until_day TEXT NOT NULL DEFAULT '', in_archive INTEGER NOT NULL DEFAULT 0,
                        weight REAL NOT NULL DEFAULT 3.0, last_touched TEXT NOT NULL DEFAULT '',
                        content_hash TEXT NOT NULL, embedding BLOB NOT NULL, updated_at REAL NOT NULL
                    );
                    CREATE TABLE associations (
                        src_id TEXT NOT NULL, dst_id TEXT NOT NULL,
                        strength REAL NOT NULL, reason TEXT NOT NULL,
                        PRIMARY KEY (src_id, dst_id)
                    );
                    """
                )
                db.execute(
                    "INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("02-Projects/temp-active.md", "02-Projects/temp-active.md", "project", "Active Sprint",
                     "Current sprint", "Current temporary sprint.", "[]", "[]", "[]", tomorrow, 0, 3.0, tomorrow, "h1", b"", 0.0),
                )
                db.execute(
                    "INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("99-Archive/linked-note.md", "99-Archive/linked-note.md", "archive", "Linked Postmortem",
                     "Root cause from previous sprint", "Detailed root cause from previous sprint.", "[]", "[]", "[]", "", 1, 2.0, yesterday, "h2", b"", 0.0),
                )
                db.execute(
                    "INSERT INTO associations VALUES (?,?,?,?)",
                    ("02-Projects/temp-active.md", "99-Archive/linked-note.md", 0.85, "wikilink"),
                )

        r_act = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "u2", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check active-alias"},
                env=clean_env,
            ).stdout
        )
        msg = r_act["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Active Sprint", msg)
        self.assertIn("Linked Postmortem", msg)
        self.assertIn("1-hop wikilink", msg)

    def test_v22_precision_guards_and_section_chunking(self) -> None:
        # 1. Generic single word ("Google" / "upload") must NOT trigger unrelated decision bullets;
        #    adjacent product bigram ("Google Flow") MUST trigger precisely.
        (self.vault / "03-Decisions" / "README.md").write_text(
            "---\ntitle: Decisions\n---\n\n"
            "- **2026-12-01 | Google Flow Upload Boundary**: Use authenticated Edge for uploads.\n"
            "- **2026-12-02 | Windows MSIX App Path Rule**: Keep app on system volume.\n",
            encoding="utf-8",
        )
        r_neg = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "p1", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Google Drive upload login failed"},
                env=self.env,
            ).stdout
        )
        self.assertEqual(r_neg, {})

        r_pos = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "p2", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Google Flow upload keeps blocking me"},
                env=self.env,
            ).stdout
        )
        self.assertIn("Google Flow", r_pos["injectSteps"][0]["systemMessage"]["systemMessage"])

        # 2. Pure-vector semantic edge must be ignored by PreInvocation 1-hop lookup
        (self.vault / "02-Projects" / "alpha-app.md").write_text(
            "---\ntitle: Alpha App\naliases: [alpha-cli]\n---\n\n# Alpha App\nCLI tool.\n",
            encoding="utf-8",
        )
        idx_db = self.vault / "98-Inbox" / "runtime" / "semantic_index.sqlite"
        idx_db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(idx_db)) as db:
            with db:
                db.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS docs (
                        entry_id TEXT PRIMARY KEY, rel_path TEXT NOT NULL, kind TEXT NOT NULL,
                        title TEXT NOT NULL, summary TEXT NOT NULL, snippet TEXT NOT NULL,
                        aliases_json TEXT NOT NULL, tags_json TEXT NOT NULL, links_json TEXT NOT NULL,
                        until_day TEXT NOT NULL DEFAULT '', in_archive INTEGER NOT NULL DEFAULT 0,
                        weight REAL NOT NULL DEFAULT 3.0, last_touched TEXT NOT NULL DEFAULT '',
                        content_hash TEXT NOT NULL, embedding BLOB NOT NULL, updated_at REAL NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS associations (
                        src_id TEXT NOT NULL, dst_id TEXT NOT NULL,
                        strength REAL NOT NULL, reason TEXT NOT NULL,
                        PRIMARY KEY (src_id, dst_id)
                    );
                    """
                )
                db.execute(
                    "INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("02-Projects/alpha-app.md#sec-0001", "02-Projects/alpha-app.md", "project", "Alpha App · Overview",
                     "CLI tool", "CLI tool.", "[]", "[]", "[]", "", 0, 3.0, "", "h1", b"", 0.0),
                )
                db.execute(
                    "INSERT INTO docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("02-Projects/unrelated.md", "02-Projects/unrelated.md", "project", "Unrelated Note",
                     "Noise", "Noise.", "[]", "[]", "[]", "", 0, 3.0, "", "h2", b"", 0.0),
                )
                db.execute(
                    "INSERT INTO associations VALUES (?,?,?,?)",
                    ("02-Projects/alpha-app.md#sec-0001", "02-Projects/unrelated.md", 0.92, "semantic"),
                )

        r_sem = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "p3", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check alpha-cli"},
                env=self.env,
            ).stdout
        )
        msg_sem = r_sem["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Alpha App", msg_sem)
        self.assertNotIn("Unrelated Note", msg_sem)

        # 3. Section-level chunking covers 01-Profile formal notes while excluding core-candidates & 04-Daily
        (self.vault / "01-Profile" / "learning.md").write_text(
            "---\ntitle: Learning Profile\n---\n\n## Section A\n" + ("Alpha content. " * 20)
            + "\n\n## Section B\n" + ("Deep acceptance criteria. " * 20) + "\n",
            encoding="utf-8",
        )
        (self.vault / "01-Profile" / "core-candidates.md").write_text("# Candidates\n- skip me\n", encoding="utf-8")
        (self.vault / "04-Daily").mkdir(parents=True, exist_ok=True)
        (self.vault / "04-Daily" / "2026-12-24.md").write_text("# Daily\n- skip daily\n", encoding="utf-8")

        sys.path.insert(0, str(SCRIPTS_DIR))
        try:
            import semantic_index as si
            entries = si.collect_vault_entries(self.vault)
        finally:
            sys.path.remove(str(SCRIPTS_DIR))
        titles = [e["title"] for e in entries]
        rels = {e["rel_path"] for e in entries}
        self.assertTrue(any("Section B" in t for t in titles))
        self.assertNotIn("01-Profile/core-candidates.md", rels)
        self.assertFalse(any(r.startswith("04-Daily/") for r in rels))

    def test_v23_two_tier_bookmarks_sec0_and_feedback_loop(self) -> None:
        clean_env = dict(self.env, AGY_CORTEX_EMBED_MODEL_DIR=str(self.tmp / "no-model"))

        # 1. Section chunking tracks exact 1-indexed line_start/line_end and sec_idx
        (self.vault / "02-Projects" / "target-doc.md").write_text(
            "---\ntitle: Target Doc\naliases: [tdoc]\n---\n\n# Target Doc\n\n"
            "## Overview\nFirst section overview text for testing canonical section zero.\n\n"
            "## Later Section\nSecond section content that must NOT be chosen as wikilink entry.\n",
            encoding="utf-8",
        )
        (self.vault / "02-Projects" / "source-doc.md").write_text(
            "---\ntitle: Source Doc\naliases: [sdoc-trigger]\n---\n\n# Source Doc\n\n"
            "## Main\nLinks to [[02-Projects/target-doc]].\n",
            encoding="utf-8",
        )

        sys.path.insert(0, str(SCRIPTS_DIR))
        try:
            import semantic_index as si

            entries = si.collect_vault_entries(self.vault)
            target_secs = sorted(
                [e for e in entries if e["rel_path"] == "02-Projects/target-doc.md"],
                key=lambda x: x["sec_idx"],
            )
            self.assertGreaterEqual(len(target_secs), 2)
            self.assertEqual(target_secs[0]["sec_idx"], 0)
            self.assertGreaterEqual(target_secs[0]["line_start"], 1)
            self.assertGreaterEqual(target_secs[0]["line_end"], target_secs[0]["line_start"])
            self.assertGreater(target_secs[1]["line_start"], target_secs[0]["line_end"])

            # Seed SQLite index directly (no ONNX needed) and run _rebuild_associations
            idx_db = self.vault / "98-Inbox" / "runtime" / "semantic_index.sqlite"
            idx_db.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(idx_db)) as db:
                db.row_factory = sqlite3.Row
                db.executescript(si.INDEX_SCHEMA)
                with db:
                    for e in entries:
                        db.execute(
                            """
                            INSERT OR REPLACE INTO docs (
                                entry_id, rel_path, kind, sec_idx, line_start, line_end,
                                title, summary, snippet, aliases_json, tags_json, links_json,
                                until_day, in_archive, weight, last_touched, content_hash, embedding, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                e["entry_id"], e["rel_path"], e["kind"], e["sec_idx"],
                                e["line_start"], e["line_end"], e["title"], e["summary"], e["snippet"],
                                json.dumps(e["aliases"]), json.dumps(e["tags"]), json.dumps(e["links"]),
                                e["until_day"], e["in_archive"], e["weight"], e["last_touched"],
                                e["content_hash"], b"", 0.0,
                            ),
                        )
                    edge_cnt = si._rebuild_associations(db)
                    self.assertGreaterEqual(edge_cnt, 2)
                    # Verify wikilink points to canonical sec_idx=0 of target-doc.md
                    row = db.execute(
                        "SELECT d.sec_idx, d.title FROM associations a JOIN docs d ON d.entry_id = a.dst_id "
                        "WHERE d.rel_path = '02-Projects/target-doc.md' LIMIT 1"
                    ).fetchone()
                    self.assertIsNotNone(row)
                    self.assertEqual(row["sec_idx"], 0)
                    self.assertIn("Overview", row["title"])
        finally:
            sys.path.remove(str(SCRIPTS_DIR))

        # 2. PreInvocation emits Tier-1 hard hit + Tier-2 directory bookmark with #Lstart-Lend
        r1 = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "fb1", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check sdoc-trigger"},
                env=clean_env,
            ).stdout
        )
        msg1 = r1["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Source Doc", msg1)
        self.assertIn("Reference Bookmarks", msg1)
        self.assertIn("02-Projects/target-doc.md#L", msg1)

        # Verify pending_bookmarks recorded for Stop hook settlement
        rt1 = json.loads((self.vault / "98-Inbox" / "runtime" / "fb1.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rt1.get("pending_bookmarks", [])), 1)

        # 3. Stop hook settles opened bookmark via read_file -> positive reinforcement (hit=1)
        tr_open = self.tmp / "tr_open.jsonl"
        target_abs = str((self.vault / "02-Projects" / "target-doc.md").resolve())
        tr_open.write_text(
            json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "<USER_REQUEST>Check sdoc-trigger</USER_REQUEST>"}) + "\n"
            + json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": target_abs}}]}) + "\n"
            + json.dumps({"step_index": 3, "type": "PLANNER_RESPONSE", "content": "Checked target doc."}) + "\n",
            encoding="utf-8",
        )
        run_script("stop_capture.py", stdin_obj={"conversationId": "fb1", "isSubagent": False, "transcriptPath": str(tr_open)}, env=clean_env)
        rep1 = run_script("memory_tool.py", ["fb-report", "--days", "7"], env=clean_env).stdout
        self.assertIn("Top Useful Hits", rep1)
        self.assertIn("hit=1/1", rep1)

        # 4. Three consecutive misses trigger 30-day soft cooldown -> edge stops firing
        tr_miss = self.tmp / "tr_miss.jsonl"
        tr_miss.write_text(
            json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "<USER_REQUEST>Check sdoc-trigger</USER_REQUEST>"}) + "\n"
            + json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "content": "Ignored bookmark."}) + "\n",
            encoding="utf-8",
        )
        for idx in range(3):
            cid = f"miss_{idx}"
            r_m = json.loads(
                run_script(
                    "pre_invocation.py",
                    stdin_obj={"conversationId": cid, "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check sdoc-trigger"},
                    env=clean_env,
                ).stdout
            )
            self.assertIn("Reference Bookmarks", r_m["injectSteps"][0]["systemMessage"]["systemMessage"])
            run_script("stop_capture.py", stdin_obj={"conversationId": cid, "isSubagent": False, "transcriptPath": str(tr_miss)}, env=clean_env)

        # 4th time: cooled down -> hard hit still fires, wikilink bookmark is suppressed
        r_cool = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "miss_after", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check sdoc-trigger"},
                env=clean_env,
            ).stdout
        )
        msg_cool = r_cool["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Source Doc", msg_cool)
        self.assertNotIn("Reference Bookmarks", msg_cool)

        # Reset stats restores it
        rst_out = run_script("memory_tool.py", ["fb-reset-stats"], env=clean_env).stdout
        self.assertIn("FB_STATS_RESET: removed=1", rst_out)

        # 5. Explicit rules: fb-mute-trigger, fb-mute-edge, fb-ban-query, fb-rules, fb-unmute
        mt_out = run_script("memory_tool.py", ["fb-mute-trigger", "02-Projects/source-doc.md", "sdoc-trigger", "--reason", "too noisy"], env=clean_env).stdout
        self.assertIn("FB_TRIGGER_ADDED", mt_out)
        tr_id = mt_out.split("id=")[1].split()[0]

        r_sup = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "sup1", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check sdoc-trigger"},
                env=clean_env,
            ).stdout
        )
        sup_msg = r_sup.get("injectSteps", [{}])[0].get("systemMessage", {}).get("systemMessage", "")
        self.assertNotIn("Direct Recall", sup_msg)
        self.assertNotIn("Source Doc", sup_msg)

        # Unmute restores trigger (100% reversible)
        un_out = run_script("memory_tool.py", ["fb-unmute", tr_id], env=clean_env).stdout
        self.assertIn("FB_RULE_REMOVED", un_out)
        r_restored = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "sup2", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check sdoc-trigger"},
                env=clean_env,
            ).stdout
        )
        self.assertIn("Source Doc", r_restored["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Mute edge suppresses wikilink 1-hop without editing Markdown
        me_out = run_script("memory_tool.py", ["fb-mute-edge", "02-Projects/source-doc.md", "02-Projects/target-doc.md"], env=clean_env).stdout
        self.assertIn("FB_EDGE_ADDED", me_out)
        ed_id = me_out.split("id=")[1].split()[0]

        r_me = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "me1", "invocationNum": 0, "isSubagent": False, "lastUserInput": "Check sdoc-trigger"},
                env=clean_env,
            ).stdout
        )
        msg_me = r_me["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Source Doc", msg_me)
        self.assertNotIn("Reference Bookmarks", msg_me)

        # Ban query & rules listing
        bq_out = run_script("memory_tool.py", ["fb-ban-query", "02-Projects/target-doc.md", "unrelated dinner chat"], env=clean_env).stdout
        self.assertIn("FB_NEG_ANCHOR_ADDED", bq_out)
        rules_out = run_script("memory_tool.py", ["fb-rules"], env=clean_env).stdout
        self.assertIn(ed_id, rules_out)
        self.assertIn("unrelated dinner chat", rules_out)

    def test_v30_disposable_sentinel_legacy_compat_and_installer(self) -> None:
        # 1. Verify installer copies references/ & templates/, notices both legacy plugins, and cleans them with --cleanup-legacy
        plugins_dir = self.tmp / "plugins_out"
        legacy_dir1 = plugins_dir / "agy-hippocampus"
        legacy_dir2 = plugins_dir / "night-index"
        for ld in (legacy_dir1, legacy_dir2):
            ld.mkdir(parents=True, exist_ok=True)
            (ld / "plugin.json").write_text("{}", encoding="utf-8")

        inst1 = run_script(
            "install.py",
            ["--plugins-dir", str(plugins_dir), "--no-init-vault"],
            env=self.env,
        ).stdout
        self.assertIn("--cleanup-legacy", inst1)
        self.assertTrue(legacy_dir1.exists())
        self.assertTrue(legacy_dir2.exists())

        installed = plugins_dir / "agy-cortex"
        self.assertTrue((installed / "references" / "rule-self-audit.md").is_file())
        self.assertTrue((installed / "templates" / "GEMINI.tier0.example.md").is_file())
        self.assertTrue((installed / "templates" / "skills-index.example.md").is_file())
        self.assertTrue((installed / "templates" / "weekly-memory-review-sidecar.example.json").is_file())
        self.assertTrue((installed / "templates" / "weekly-rule-audit-sidecar.example.json").is_file())

        inst2 = run_script(
            "install.py",
            ["--plugins-dir", str(plugins_dir), "--no-init-vault", "--cleanup-legacy"],
            env=self.env,
        ).stdout
        self.assertIn("Removed legacy plugin directory", inst2)
        self.assertFalse(legacy_dir1.exists())
        self.assertFalse(legacy_dir2.exists())

        # Legacy NIGHT_INDEX_VAULT & AGY_MEMORY_VAULT env fallbacks still work seamlessly
        for legacy_var in ("NIGHT_INDEX_VAULT", "AGY_MEMORY_VAULT"):
            legacy_vault = self.tmp / f"legacy_{legacy_var.lower()}"
            legacy_env = dict(os.environ, **{legacy_var: str(legacy_vault)})
            legacy_env.pop("AGY_CORTEX_VAULT", None)
            if legacy_var == "AGY_MEMORY_VAULT":
                legacy_env.pop("NIGHT_INDEX_VAULT", None)
            run_script("memory_tool.py", ["init"], env=legacy_env)
            self.assertTrue((legacy_vault / "00-Core.md").is_file())

        # 2. Stop hook disposable sentinel boundary suite
        art_dir = self.tmp / "artifact_conv_v24"
        disp_dir = art_dir / "scratch" / "_disposable"
        transcript = self.tmp / "transcript_v24.jsonl"
        art_dir.mkdir(parents=True, exist_ok=True)
        transcript.write_text(
            json.dumps({"step_index": 1, "type": "USER_INPUT", "created_at": "2026-12-29T10:00:00Z", "content": "<USER_REQUEST>Build report</USER_REQUEST>"}) + "\n"
            + json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": "2026-12-29T10:00:05Z", "content": "Report ready."}) + "\n",
            encoding="utf-8",
        )
        base_ev = {
            "conversationId": "conv-v24-sentinel",
            "isSubagent": False,
            "transcriptPath": str(transcript),
            "artifactDirectoryPath": str(art_dir),
            "workspacePaths": [],
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        }

        # Missing _disposable -> allow {} and capture inbox once
        r1 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r1, {})
        inbox_files = list((self.vault / "98-Inbox").glob("*/conv-v24.jsonl"))
        self.assertEqual(len(inbox_files), 1)
        self.assertEqual(len(inbox_files[0].read_text(encoding="utf-8").splitlines()), 2)

        # Non-empty _disposable -> triggers continue once, inbox NOT duplicated
        disp_dir.mkdir(parents=True, exist_ok=True)
        f_a = disp_dir / "preview.png"
        f_b = disp_dir / "probe.py"
        f_a.write_bytes(b"png123")
        f_b.write_text("print(1)", encoding="utf-8")
        r2 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r2.get("decision"), "continue")
        self.assertIn("scratch/_disposable/", r2.get("reason", ""))
        self.assertEqual(len(inbox_files[0].read_text(encoding="utf-8").splitlines()), 2)

        # Same signature -> allow {} (no duplicate nag)
        r3 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r3, {})

        # Emptied -> allow {} AND stale signature cleared
        f_a.unlink()
        f_b.unlink()
        r4 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r4, {})
        rt_file = self.vault / "98-Inbox" / "runtime" / "conv-v24-sentinel.json"
        self.assertNotIn("disposable_reminded_sig", json.loads(rt_file.read_text(encoding="utf-8")))

        # Re-appeared identical files -> re-triggers continue
        f_a.write_bytes(b"png123")
        f_b.write_text("print(1)", encoding="utf-8")
        r5 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r5.get("decision"), "continue")

        # continuationActive=True -> allow {}
        (disp_dir / "extra.tmp").write_text("x", encoding="utf-8")
        r6 = json.loads(run_script("stop_capture.py", stdin_obj=dict(base_ev, continuationActive=True), env=self.env).stdout)
        self.assertEqual(r6, {})

        # Abnormal terminationReason -> allow {}
        for reason in ("ERROR", "USER_CANCELED", "MAX_INVOCATIONS"):
            r7 = json.loads(run_script("stop_capture.py", stdin_obj=dict(base_ev, terminationReason=reason), env=self.env).stdout)
            self.assertEqual(r7, {})

        # Subagent -> allow {}
        r_sub = json.loads(run_script("stop_capture.py", stdin_obj=dict(base_ev, isSubagent=True), env=self.env).stdout)
        self.assertEqual(r_sub, {})

        # Opt-out via AGY_CORTEX_DISPOSABLE_SENTINEL=0 and legacy vars -> allow {}
        for var in ("AGY_CORTEX_DISPOSABLE_SENTINEL", "NIGHT_INDEX_DISPOSABLE_SENTINEL", "AGY_DISPOSABLE_SENTINEL"):
            off_env = dict(self.env, **{var: "0"})
            r_off = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=off_env).stdout)
            self.assertEqual(r_off, {})

        # Corrupted runtime JSON -> recovers cleanly
        rt_file.write_text("{CORRUPT!!!", encoding="utf-8")
        r8 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r8.get("decision"), "continue")

        # Symlink / NTFS Junction inside _disposable must NEVER be traversed
        for child in disp_dir.iterdir():
            child.unlink()
        run_script("stop_capture.py", stdin_obj=base_ev, env=self.env)
        outside = self.tmp / "outside_protected"
        outside.mkdir(exist_ok=True)
        (outside / "secret.txt").write_text("stay outside", encoding="utf-8")
        link_path = disp_dir / "linked_out"
        linked = False
        if os.name == "nt":
            mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_path), str(outside)], capture_output=True, text=True)
            linked = mk.returncode == 0
        else:
            try:
                link_path.symlink_to(outside, target_is_directory=True)
                linked = True
            except OSError:
                linked = False
        if linked:
            try:
                r9 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
                self.assertEqual(r9, {})
            finally:
                if os.name == "nt":
                    subprocess.run(["cmd", "/c", "rmdir", str(link_path)], check=False)
                else:
                    link_path.unlink(missing_ok=True)
        self.assertTrue((outside / "secret.txt").is_file())

    def test_v40_zero_blackout_inbox_urls_profile_and_coverage(self) -> None:
        clean_env = dict(self.env, AGY_CORTEX_EMBED_MODEL_DIR=str(self.tmp / "no-model"))

        # 1. Stop hook captures query/fragment-stripped URLs & BROWSER_HOST_FACTS origins while ignoring localhost
        tr_urls = self.tmp / "tr_urls.jsonl"
        now_dt = datetime.datetime.now(datetime.timezone.utc)
        t1 = (now_dt - datetime.timedelta(hours=5)).isoformat()
        t2 = (now_dt - datetime.timedelta(hours=4, minutes=50)).isoformat()
        tr_urls.write_text(
            json.dumps({
                "step_index": 1,
                "type": "USER_INPUT",
                "created_at": t1,
                "content": "<USER_REQUEST>Open DesignHub at https://designhub.example.org/board/42?token=SECRET#top and check http://127.0.0.1:9876/local</USER_REQUEST>",
            }) + "\n"
            + json.dumps({
                "step_index": 2,
                "type": "SYSTEM",
                "created_at": t1,
                "content": "BROWSER_HOST_FACTS visited_origins=['https://review.example.org/thread/99?auth=abc']",
            }) + "\n"
            + json.dumps({
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": t1,
                "content": "Opened DesignHub and synced feedback.",
            }) + "\n"
            + json.dumps({
                "step_index": 4,
                "type": "USER_INPUT",
                "created_at": t2,
                "content": "<USER_REQUEST>Great, wrap it up</USER_REQUEST>",
            }) + "\n",
            encoding="utf-8",
        )
        run_script(
            "stop_capture.py",
            stdin_obj={"conversationId": "urlconv1abcd", "isSubagent": False, "transcriptPath": str(tr_urls)},
            env=clean_env,
        )

        # Verify query/fragment stripped from both text and urls, and localhost excluded from urls
        today = datetime.date.today().isoformat()
        shard = self.vault / "98-Inbox" / today / "urlconv1.jsonl"
        self.assertTrue(shard.is_file())
        raw_shard = shard.read_text(encoding="utf-8")
        first_rec = json.loads(raw_shard.splitlines()[0])
        self.assertIn("https://designhub.example.org/board/42", first_rec.get("urls", []))
        self.assertIn("https://review.example.org/thread/99", first_rec.get("urls", []))
        self.assertFalse(any("127.0.0.1" in u for u in first_rec.get("urls", [])))
        self.assertNotIn("SECRET", raw_shard)
        self.assertNotIn("auth=abc", raw_shard)

        # 2. SessionStart 2h-24h working memory preserves Topic anchor + Latest + Entities + clean URLs
        ss = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "new_win_1", "isSubagent": False}, env=clean_env).stdout
        )
        ss_msg = ss["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("DesignHub", ss_msg)
        self.assertIn("https://designhub.example.org/board/42", ss_msg)
        self.assertIn("Topic", ss_msg)

        # 3. PreInvocation Tier 1 scans 01-Profile/preferences.md & Tier 2 surfaces recent 7d 98-Inbox bookmark
        (self.vault / "01-Profile" / "preferences.md").write_text(
            "---\ntitle: Preferences\npinned: true\n---\n\n"
            "- **Staging Portal Endpoint**: Always open `https://staging.example.org/console` in built-in browser.\n",
            encoding="utf-8",
        )
        pre = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={
                    "conversationId": "new_win_2",
                    "invocationNum": 0,
                    "isSubagent": False,
                    "lastUserInput": "Check DesignHub and Staging Portal",
                },
                env=clean_env,
            ).stdout
        )
        pre_msg = pre["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("01-Profile/preferences.md", pre_msg)
        self.assertIn("staging.example.org/console", pre_msg)
        self.assertIn("recent 7d inbox", pre_msg)
        self.assertIn("https://designhub.example.org/board/42", pre_msg)
        self.assertIn("miss != absent", pre_msg)

        # 4. memory_tool.py search unifies notes + 98-Inbox and prints [coverage] watermark
        s_hit = run_script("memory_tool.py", ["search", "DesignHub"], env=clean_env).stdout
        self.assertIn("urlconv1", s_hit)
        self.assertIn("https://designhub.example.org/board/42", s_hit)
        self.assertIn("[coverage]", s_hit)

        s_no_ib = run_script("memory_tool.py", ["search", "DesignHub", "--no-inbox", "--lexical"], env=clean_env).stdout
        self.assertIn("NO_MATCHES", s_no_ib)
        self.assertIn("[coverage]", s_no_ib)


if __name__ == "__main__":
    unittest.main()
