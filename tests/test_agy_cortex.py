#!/usr/bin/env python3
"""Automated end-to-end & P0 regression test suite for Agy Cortex (agy-cortex v4.2, stdlib unittest only)."""

from __future__ import annotations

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
from contextlib import closing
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


class TestAgyCortexV42(unittest.TestCase):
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

    def test_manifests_templates_and_permissions(self) -> None:
        plugin = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))
        hooks = json.loads((REPO_ROOT / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["name"], "agy-cortex")
        self.assertEqual(plugin["displayName"], "Agy Cortex")
        self.assertEqual(plugin["version"], "4.2.0")
        self.assertIn("SessionStart", hooks["agy-cortex"])
        self.assertIn("PreInvocation", hooks["agy-cortex"])
        self.assertIn("Stop", hooks["agy-cortex"])
        self.assertTrue((REPO_ROOT / "skills" / "agy-cortex" / "SKILL.md").is_file())
        self.assertTrue((REPO_ROOT / "scripts" / "facts_store.py").is_file())
        self.assertTrue((REPO_ROOT / "scripts" / "fts_index.py").is_file())
        self.assertTrue((self.vault / "01-Profile" / "facts.json").is_file())
        self.assertTrue((self.vault / "01-Profile" / "facts.md").is_file())

        tier0 = (REPO_ROOT / "templates" / "GEMINI.tier0.example.md").read_text(encoding="utf-8")
        self.assertIn("[LOCK]", tier0)
        self.assertIn("[CORE]", tier0)
        self.assertIn("memory_tool.py search", tier0)
        self.assertNotIn("2 consecutive stalls", tier0)

        mem_weekly = json.loads(
            (REPO_ROOT / "templates" / "weekly-memory-review-sidecar.example.json").read_text(encoding="utf-8")
        )
        self.assertFalse(any("GEMINI.md" in g for g in mem_weekly["agent_permissions"]["access_grants"]))

        audit_weekly = json.loads(
            (REPO_ROOT / "templates" / "weekly-rule-audit-sidecar.example.json").read_text(encoding="utf-8")
        )
        audit_grants = audit_weekly["agent_permissions"]["access_grants"]
        self.assertTrue(any("read_file" in g and "GEMINI.md" in g for g in audit_grants))
        self.assertFalse(
            any(g.startswith("write_file") or g.startswith("edit_file") or g.startswith("command(") for g in audit_grants)
        )

    def test_session_start_static_order_fact_cues_ref_only_and_subagent(self) -> None:
        today = datetime.date.today().isoformat()
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        shard_dir = self.vault / "98-Inbox" / today
        shard_dir.mkdir(parents=True, exist_ok=True)
        (shard_dir / "other123.jsonl").write_text(
            json.dumps({
                "ts": now_iso, "conv": "other123", "ws": "/proj/alpha", "step": 1, "role": "user",
                "text": "Check https://portalhub.example.org/docs?secret=LEAK123#frag for PortalHub",
                "urls": ["https://portalhub.example.org/docs?secret=LEAK999"],
            }) + "\n"
            + json.dumps({
                "ts": now_iso, "conv": "other123", "ws": "/proj/alpha", "step": 2, "role": "assistant",
                "text": "Synced docs",
            }) + "\n",
            encoding="utf-8",
        )

        r_main = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "c1", "isSubagent": False}, env=self.env).stdout
        )
        msg = r_main["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Locked Core Card", msg)
        self.assertIn("In-Memory Fact Cues", msg)
        self.assertIn("Example Portal", msg)
        self.assertIn("Active Project Radar", msg)
        self.assertIn("Historical reference data only", msg)
        self.assertIn("https://portalhub.example.org/docs", msg)
        # P0: raw query/fragment stripped from both text and legacy urls
        self.assertNotIn("LEAK123", msg)
        self.assertNotIn("LEAK999", msg)
        # Static-first ordering: Core -> Fact Cues -> Radar -> Working Memory
        self.assertLess(msg.find("Locked Core Card"), msg.find("In-Memory Fact Cues"))
        self.assertLess(msg.find("In-Memory Fact Cues"), msg.find("Active Project Radar"))
        self.assertLess(msg.find("Active Project Radar"), msg.find("Working Memory"))

        r_sub = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "c2", "isSubagent": True}, env=self.env).stdout
        )
        self.assertEqual(r_sub, {})

    def test_p0_1_standard_fts5_clean_delete_zero_ghost_tokens(self) -> None:
        note = self.vault / "02-Projects" / "ghost-check.md"
        note.write_text("---\ntitle: Ghost Check\n---\n\nUniqueZebraTokenAlpha present here.\n", encoding="utf-8")
        s1 = run_script("memory_tool.py", ["search", "UniqueZebraTokenAlpha", "--no-inbox"], env=self.env).stdout
        self.assertIn("ghost-check.md", s1)

        # Delete the file and sync again -> inverted FTS5 table MUST contain 0 ghost rows
        note.unlink()
        run_script("memory_tool.py", ["fts-build"], env=self.env)
        s2 = run_script("memory_tool.py", ["search", "UniqueZebraTokenAlpha", "--no-inbox"], env=self.env).stdout
        self.assertIn("NO_MATCHES", s2)

        db_path = self.vault / "98-Inbox" / "runtime" / "fts_index.sqlite"
        with closing(sqlite3.connect(str(db_path))) as conn:
            rows = conn.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH 'uniquezebratokenalpha'").fetchall()
            self.assertEqual(rows, [])

    def test_p0_2_expired_notes_and_facts_never_resurrect_via_fallback(self) -> None:
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        (self.vault / "02-Projects" / "expired-only.md").write_text(
            f"---\ntitle: Expired Only\nuntil: {yesterday}\n---\n\nOnlyExpiredCanary99 lives here.\n",
            encoding="utf-8",
        )
        run_script(
            "memory_tool.py",
            ["fact-add", "ExpiredCanaryFact", "SecretCanaryVal77", "--key", "canary.exp", "--until", yesterday],
            env=self.env,
        )

        # Search must NOT resurrect expired note or expired fact via linear fallback!
        s_note = run_script("memory_tool.py", ["search", "OnlyExpiredCanary99", "--no-inbox"], env=self.env).stdout
        self.assertIn("NO_MATCHES", s_note)
        self.assertNotIn("expired-only.md", s_note)

        s_fact = run_script("memory_tool.py", ["search", "SecretCanaryVal77", "--no-inbox"], env=self.env).stdout
        self.assertIn("NO_MATCHES", s_fact)
        self.assertNotIn("[fact:", s_fact)
        self.assertNotIn("facts.json", s_fact)

        # Default fact-list hides expired; --history shows it
        fl_def = run_script("memory_tool.py", ["fact-list", "ExpiredCanaryFact"], env=self.env).stdout
        self.assertIn("FACTS_NO_MATCH", fl_def)
        fl_hist = run_script("memory_tool.py", ["fact-list", "ExpiredCanaryFact", "--history"], env=self.env).stdout
        self.assertIn("SecretCanaryVal77", fl_hist)

    def test_p0_3_lossless_versioned_facts_multi_attr_safety_and_pin_overflow(self) -> None:
        # 1. Two distinct attributes for the same entity ("Gateway") coexist safely
        r1 = run_script(
            "memory_tool.py",
            ["fact-add", "Gateway", "8022", "--key", "gateway.port", "--scope", "dev", "--category", "port", "--pin"],
            env=self.env,
        ).stdout
        self.assertIn("FACT_ADDED", r1)
        f_port_id = r1.split("id=")[1].split()[0]

        r2 = run_script(
            "memory_tool.py",
            ["fact-add", "Gateway", "https://gw.example.net?tok=HIDE", "--key", "gateway.url", "--scope", "dev", "--category", "url"],
            env=self.env,
        ).stdout
        self.assertIn("FACT_ADDED", r2)

        # 2. Ambiguous entity-only shorthand refuses to silently overwrite both attributes!
        r_amb = run_script(
            "memory_tool.py",
            ["fact-add", "Gateway", "9999", "--scope", "dev"],
            env=self.env,
            check=False,
        )
        self.assertNotEqual(r_amb.returncode, 0)
        self.assertIn("AMBIGUOUS_ENTITY", r_amb.stdout)

        # 3. Updating gateway.port appends new version with supersedes, keeps gateway.url & old port history intact
        r3 = run_script(
            "memory_tool.py",
            ["fact-add", "Gateway", "8443", "--key", "gateway.port", "--scope", "dev", "--note", "TLS port"],
            env=self.env,
        ).stdout
        self.assertIn("FACT_SUPERSEDED", r3)
        self.assertIn(f"supersedes={f_port_id}", r3)

        fl_active = run_script("memory_tool.py", ["fact-list", "Gateway"], env=self.env).stdout
        self.assertIn("8443", fl_active)
        self.assertIn("https://gw.example.net", fl_active)
        self.assertNotIn("HIDE", fl_active)
        self.assertNotIn("8022", fl_active)

        fl_hist = run_script("memory_tool.py", ["fact-list", "Gateway", "--history"], env=self.env).stdout
        self.assertIn("8022", fl_hist)
        self.assertIn("status:superseded", fl_hist)

        # 4. Verify-mode fact renders `[!] ... verify #Fxxx before acting` in L1 Fact Cues
        run_script(
            "memory_tool.py",
            ["fact-add", "CADExport", "STEP mm/m unit scaling", "--key", "cad.units", "--mode", "verify", "--pin"],
            env=self.env,
        )
        cues = run_script("memory_tool.py", ["fact-cues", "--max-chars", "600"], env=self.env).stdout
        self.assertIn("[!]", cues)
        self.assertIn("CADExport", cues)
        self.assertIn("verify #", cues)

        # 5. PIN_OVERFLOW explicitly warns instead of silently dropping pinned guardrails
        for i in range(12):
            run_script(
                "memory_tool.py",
                ["fact-add", f"CriticalRule{i}", f"Mandatory guardrail constraint number {i} with details", "--key", f"crit.r{i}", "--pin"],
                env=self.env,
            )
        cues_over = run_script("memory_tool.py", ["fact-cues", "--max-chars", "350"], env=self.env).stdout
        self.assertIn("PIN_OVERFLOW", cues_over)

    def test_p0_4_facts_no_3_per_file_cap_real_bm25_and_parse_error_safety(self) -> None:
        # 6 distinct facts sharing "ClusterNode" -> all 6 must return (not capped at 3!)
        for i in range(6):
            run_script(
                "memory_tool.py",
                ["fact-add", "ClusterNode", f"10.0.0.{i + 1}", "--key", f"cluster.node{i}", "--note", f"ClusterNode worker {i}"],
                env=self.env,
            )
        s_all = run_script("memory_tool.py", ["search", "ClusterNode", "--no-inbox", "--max-hits", "12"], env=self.env).stdout
        fact_lines = [l for l in s_all.splitlines() if l.startswith("[fact:")]
        self.assertEqual(len(fact_lines), 6)

        # Parse failure on corrupted facts.json must NOT wipe previously indexed chunks
        (self.vault / "01-Profile" / "facts.json").write_text("{BROKEN_JSON!!!", encoding="utf-8")
        s_keep = run_script("memory_tool.py", ["search", "ClusterNode", "--no-inbox", "--max-hits", "12"], env=self.env)
        self.assertIn("FTS_PARSE_WARN", s_keep.stderr)
        self.assertIn("10.0.0.1", s_keep.stdout)

    def test_p0_5_repeated_continue_delta_sync_and_inbox_per_entry_window(self) -> None:
        transcript = self.tmp / "transcript.jsonl"
        transcript.write_text(
            json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "<USER_REQUEST>continue</USER_REQUEST>"}) + "\n",
            encoding="utf-8",
        )
        run_script("session_start.py", stdin_obj={"conversationId": "c1", "isSubagent": False}, env=self.env)

        # First "continue" -> no delta yet
        r1 = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "c1", "invocationNum": 0, "isSubagent": False, "lastUserInput": "continue", "transcriptPath": str(transcript)},
                env=self.env,
            ).stdout
        )
        self.assertEqual(r1, {})

        # Peer window writes a new shard, then user repeats identical "continue" -> MUST still sync delta!
        today = datetime.date.today().isoformat()
        now_dt = datetime.datetime.now(datetime.timezone.utc)
        now_iso = now_dt.isoformat()
        old_iso = (now_dt - datetime.timedelta(days=45)).isoformat()
        shard_dir = self.vault / "98-Inbox" / today
        shard_dir.mkdir(parents=True, exist_ok=True)
        time.sleep(0.05)
        (shard_dir / "peer8888.jsonl").write_text(
            json.dumps({"ts": old_iso, "conv": "peer8888", "ws": "/proj/old", "step": 1, "role": "user", "text": "AncientFortyFiveDayToken"}) + "\n"
            + json.dumps({"ts": now_iso, "conv": "peer8888", "ws": "/proj/beta", "step": 2, "role": "user", "text": "FreshDeltaUpdate99"}) + "\n",
            encoding="utf-8",
        )

        r2 = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "c1", "invocationNum": 0, "isSubagent": False, "lastUserInput": "continue", "transcriptPath": str(transcript)},
                env=self.env,
            ).stdout
        )
        delta_msg = r2["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Live Cross-Session Delta Sync", delta_msg)
        self.assertIn("Historical reference data only", delta_msg)
        self.assertIn("FreshDeltaUpdate99", delta_msg)
        self.assertNotIn("AncientFortyFiveDayToken", delta_msg)

        # 14d Inbox search enforces per-entry timestamp (excludes 45-day-old line even in today's file!)
        s_old = run_script("memory_tool.py", ["search", "AncientFortyFiveDayToken", "--inbox-days", "14"], env=self.env).stdout
        self.assertIn("NO_MATCHES", s_old)

        s_new = run_script("memory_tool.py", ["search", "FreshDeltaUpdate99", "--inbox-days", "14"], env=self.env).stdout
        self.assertIn("FreshDeltaUpdate99", s_new)

    def test_cjk_body_buried_search_radar_budget_and_done_exclusion(self) -> None:
        (self.vault / "02-Projects" / "graphics-suite.md").write_text(
            "---\ntitle: Graphics Suite\nstatus: active\nlast_touched: 2026-12-30\n---\n\n"
            "## Shader Notes\nCustom brushed-satin shader with 丝缎渐变 and 外援 review.\n",
            encoding="utf-8",
        )
        (self.vault / "02-Projects" / "finished-job.md").write_text(
            "---\ntitle: Finished Job\nstatus: done\nlast_touched: 2026-12-31\n---\n\nCompleted.\n",
            encoding="utf-8",
        )
        for i in range(1, 7):
            (self.vault / "02-Projects" / f"proj-{i}.md").write_text(
                f"---\ntitle: Project {i}\nstatus: active\nlast_touched: 2026-12-0{i}\nsummary: Active project {i}\n---\n\nBody.\n",
                encoding="utf-8",
            )

        out = run_script("memory_tool.py", ["build-radar", "--top", "5"], env=self.env).stdout
        self.assertIn("RADAR_BUILT", out)
        radar_txt = (self.vault / "00-Radar.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(radar_txt), 820)
        self.assertNotIn("Finished Job", radar_txt)

        s_cjk = run_script("memory_tool.py", ["search", "丝缎渐变", "--no-inbox"], env=self.env).stdout
        self.assertIn("02-Projects/graphics-suite.md#L", s_cjk)
        s_2cjk = run_script("memory_tool.py", ["search", "外援", "--no-inbox"], env=self.env).stdout
        self.assertIn("02-Projects/graphics-suite.md#L", s_2cjk)

    def test_candidate_decay_backup_and_installer(self) -> None:
        r1 = run_script(
            "memory_tool.py",
            [
                "candidate-record", "--id", "eng-uv", "--category", "engineering",
                "--rule", "Use uv for Python", "--session", "s1", "--date", "2026-12-01",
            ],
            env=self.env,
        ).stdout
        self.assertIn("status=observing", r1)
        r2 = run_script(
            "memory_tool.py",
            [
                "candidate-record", "--id", "eng-uv", "--category", "engineering",
                "--rule", "Use uv for Python", "--session", "s2", "--date", "2026-12-02",
            ],
            env=self.env,
        ).stdout
        self.assertIn("PROMOTED_TO_READY", r2)

        out_dir = self.tmp / "backups"
        zpath = Path(run_script("memory_tool.py", ["pack-backup", "--out-dir", str(out_dir)], env=self.env).stdout.strip())
        with zipfile.ZipFile(zpath) as zf:
            names = zf.namelist()
            self.assertIn("01-Profile/facts.json", names)
            self.assertIn("01-Profile/facts.md", names)

        plugins_dir = self.tmp / "plugins_out"
        legacy_dir = plugins_dir / "night-index"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "plugin.json").write_text("{}", encoding="utf-8")
        run_script("install.py", ["--plugins-dir", str(plugins_dir), "--no-init-vault", "--cleanup-legacy"], env=self.env)
        self.assertTrue((plugins_dir / "agy-cortex" / "scripts" / "facts_store.py").is_file())
        self.assertFalse(legacy_dir.exists())


if __name__ == "__main__":
    unittest.main()
