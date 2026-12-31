#!/usr/bin/env python3
"""Automated end-to-end test suite for Agy Cortex (agy-cortex v4.1 · Pull-First, stdlib unittest only)."""

from __future__ import annotations

import datetime
import json
import os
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


class TestAgyCortexV41PullFirst(unittest.TestCase):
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
        self.assertEqual(plugin["version"], "4.1.0")
        self.assertIn("SessionStart", hooks["agy-cortex"])
        self.assertIn("PreInvocation", hooks["agy-cortex"])
        self.assertIn("Stop", hooks["agy-cortex"])
        self.assertTrue((REPO_ROOT / "skills" / "agy-cortex" / "SKILL.md").is_file())
        self.assertTrue((REPO_ROOT / "references" / "rule-self-audit.md").is_file())
        self.assertTrue((REPO_ROOT / "templates" / "GEMINI.tier0.example.md").is_file())
        self.assertTrue((REPO_ROOT / "templates" / "skills-index.example.md").is_file())
        self.assertTrue((self.vault / "01-Profile" / "facts.md").is_file())

        # Anti-rigidity Tier 0 baseline must contain [LOCK], [CORE], and Pull-First search guidance
        tier0 = (REPO_ROOT / "templates" / "GEMINI.tier0.example.md").read_text(encoding="utf-8")
        self.assertIn("[LOCK]", tier0)
        self.assertIn("[CORE]", tier0)
        self.assertIn("memory_tool.py search", tier0)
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
        self.assertFalse(
            any(g.startswith("write_file") or g.startswith("edit_file") or g.startswith("command(") for g in audit_grants)
        )

    def test_session_start_dual_card_working_memory_and_subagent(self) -> None:
        today = datetime.date.today().isoformat()
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        shard_dir = self.vault / "98-Inbox" / today
        shard_dir.mkdir(parents=True, exist_ok=True)
        (shard_dir / "other123.jsonl").write_text(
            json.dumps({
                "ts": now_iso, "conv": "other123", "ws": "/proj/alpha", "step": 1, "role": "user",
                "text": "Refactored cache layer for PortalHub", "urls": ["https://portalhub.example.org/docs"],
            }) + "\n"
            + json.dumps({
                "ts": now_iso, "conv": "other123", "ws": "/proj/alpha", "step": 2, "role": "assistant",
                "text": "All cache tests passing",
            }) + "\n",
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
        self.assertIn("https://portalhub.example.org/docs", msg)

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

    def test_pre_invocation_zero_push_noise_delta_sync_and_compact(self) -> None:
        # Even when a project & decision contain matching keywords, Pull-First PreInvocation injects ZERO push-flashbacks
        (self.vault / "02-Projects" / "quantum-router.md").write_text(
            "---\ntitle: Quantum Router\naliases: [edge-gw, qrouter]\n---\n\n# Quantum Router\nCustom proxy.\n",
            encoding="utf-8",
        )
        (self.vault / "03-Decisions" / "README.md").write_text(
            "---\ntitle: Decisions\n---\n\n- **2026-10-01 | Windows IME Memory Bug**: Disable legacy switching.\n",
            encoding="utf-8",
        )
        transcript = self.tmp / "transcript.jsonl"
        transcript.write_text(
            json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "<USER_REQUEST>hi</USER_REQUEST>"}) + "\n",
            encoding="utf-8",
        )

        # Initialize runtime via SessionStart
        run_script("session_start.py", stdin_obj={"conversationId": "c1", "isSubagent": False}, env=self.env)

        # Steady-state invocationNum > 0 -> {}
        r_loop = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={"conversationId": "c1", "invocationNum": 1, "lastUserInput": "edge-gw"},
                env=self.env,
            ).stdout
        )
        self.assertEqual(r_loop, {})

        # Fresh user input mentioning edge-gw / IME memory -> {} (zero push-flashback noise!)
        r_no_push = json.loads(
            run_script(
                "pre_invocation.py",
                stdin_obj={
                    "conversationId": "c1",
                    "invocationNum": 0,
                    "isSubagent": False,
                    "lastUserInput": "Debug edge-gw and memory system IME",
                    "transcriptPath": str(transcript),
                },
                env=self.env,
            ).stdout
        )
        self.assertEqual(r_no_push, {})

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
        self.assertNotIn("Direct Recall", delta_msg)
        self.assertNotIn("Reference Bookmarks", delta_msg)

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

    def test_pull_first_fts5_full_body_cjk_facts_and_inbox(self) -> None:
        # 1. Add atomic fact via CLI -> immediately searchable with top ranking
        fadd = run_script(
            "memory_tool.py",
            ["fact-add", "DesignStudio", "Art reviewer at https://studio.example.org/new via built-in browser", "--category", "collaborator"],
            env=self.env,
        ).stdout
        self.assertIn("FACT_ADDED", fadd)

        # Updating same entity replaces in place rather than duplicating
        fupd = run_script(
            "memory_tool.py",
            ["fact-add", "DesignStudio", "Art reviewer at https://studio.example.org/v2 via built-in browser", "--category", "collaborator"],
            env=self.env,
        ).stdout
        self.assertIn("FACT_UPDATED", fupd)

        flist = run_script("memory_tool.py", ["fact-list", "DesignStudio"], env=self.env).stdout
        self.assertIn("https://studio.example.org/v2", flist)
        self.assertNotIn("/new", flist)

        # 2. Buried fact inside a long project body (NOT in YAML aliases) & 2-char CJK words in 04-Daily
        (self.vault / "02-Projects" / "graphics-suite.md").write_text(
            "---\ntitle: Graphics Suite\nstatus: active\nlast_touched: 2026-12-30\n---\n\n"
            "# Graphics Suite\n\n## Architecture\n"
            + ("Routine setup paragraph.\n" * 20)
            + "\n## Shader Notes\nCustom brushed-satin gradient shader with 丝缎渐变 and 外援 review.\n",
            encoding="utf-8",
        )
        (self.vault / "04-Daily" / "2026-12-28.md").write_text(
            "# Daily 2026-12-28\n- Coordinated with DesignStudio on UI motion tokens.\n",
            encoding="utf-8",
        )
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        (self.vault / "02-Projects" / "expired-note.md").write_text(
            f"---\ntitle: Expired Note\nuntil: {yesterday}\n---\n\nDesignStudio expired mention.\n",
            encoding="utf-8",
        )

        # 3. Auto-syncing FTS5 search hits facts.md first, includes 04-Daily, and skips expired `until` note
        s_ds = run_script("memory_tool.py", ["search", "DesignStudio", "--no-inbox"], env=self.env).stdout
        lines = [l for l in s_ds.splitlines() if l.strip()]
        self.assertTrue(lines[0].startswith("[fact:"))
        self.assertIn("01-Profile/facts.md#L", lines[0])
        self.assertIn("04-Daily/2026-12-28.md#L", s_ds)
        self.assertNotIn("expired-note.md", s_ds)
        self.assertIn("[coverage]", s_ds)

        # 4. Buried body text (4-char & 2-char CJK) found with exact line ranges, zero YAML alias needed
        s_satin = run_script("memory_tool.py", ["search", "丝缎渐变", "--no-inbox"], env=self.env).stdout
        self.assertIn("02-Projects/graphics-suite.md#L", s_satin)
        self.assertIn("丝缎渐变", s_satin)

        s_2cjk = run_script("memory_tool.py", ["search", "外援", "--no-inbox"], env=self.env).stdout
        self.assertIn("02-Projects/graphics-suite.md#L", s_2cjk)

        # 5. Live 98-Inbox capture strips sensitive URL query/fragment & surfaces in unified search
        tr_urls = self.tmp / "tr_urls.jsonl"
        now_dt = datetime.datetime.now(datetime.timezone.utc)
        t1 = (now_dt - datetime.timedelta(hours=5)).isoformat()
        t2 = (now_dt - datetime.timedelta(hours=4, minutes=50)).isoformat()
        tr_urls.write_text(
            json.dumps({
                "step_index": 1, "type": "USER_INPUT", "created_at": t1,
                "content": "<USER_REQUEST>Open RenderBench at https://bench.example.org/run/7?token=SECRET#top and http://127.0.0.1:9876/local</USER_REQUEST>",
            }) + "\n"
            + json.dumps({
                "step_index": 2, "type": "SYSTEM", "created_at": t1,
                "content": "BROWSER_HOST_FACTS visited_origins=['https://review.example.org/thread/99?auth=abc']",
            }) + "\n"
            + json.dumps({
                "step_index": 3, "type": "PLANNER_RESPONSE", "created_at": t1,
                "content": "Uploaded RenderBench results.",
            }) + "\n"
            + json.dumps({
                "step_index": 4, "type": "USER_INPUT", "created_at": t2,
                "content": "<USER_REQUEST>Great, wrap it up</USER_REQUEST>",
            }) + "\n",
            encoding="utf-8",
        )
        run_script(
            "stop_capture.py",
            stdin_obj={"conversationId": "urlconv1abcd", "isSubagent": False, "transcriptPath": str(tr_urls)},
            env=self.env,
        )

        today = datetime.date.today().isoformat()
        shard = self.vault / "98-Inbox" / today / "urlconv1.jsonl"
        self.assertTrue(shard.is_file())
        raw_shard = shard.read_text(encoding="utf-8")
        first_rec = json.loads(raw_shard.splitlines()[0])
        self.assertIn("https://bench.example.org/run/7", first_rec.get("urls", []))
        self.assertIn("https://review.example.org/thread/99", first_rec.get("urls", []))
        self.assertFalse(any("127.0.0.1" in u for u in first_rec.get("urls", [])))
        self.assertNotIn("SECRET", raw_shard)
        self.assertNotIn("auth=abc", raw_shard)

        # Unified search surfaces recent 98-Inbox immediately
        s_ib = run_script("memory_tool.py", ["search", "RenderBench"], env=self.env).stdout
        self.assertIn("urlconv1", s_ib)
        self.assertIn("https://bench.example.org/run/7", s_ib)
        self.assertIn("[coverage]", s_ib)

        # SessionStart 2h-24h working memory preserves Topic anchor + Entities + clean URL
        ss = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "new_win_1", "isSubagent": False}, env=self.env).stdout
        )
        ss_msg = ss["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("RenderBench", ss_msg)
        self.assertIn("https://bench.example.org/run/7", ss_msg)
        self.assertIn("Topic", ss_msg)

        # --no-inbox returns NO_MATCHES with explicit [coverage] watermark
        s_none = run_script("memory_tool.py", ["search", "RenderBench", "--no-inbox"], env=self.env).stdout
        self.assertIn("NO_MATCHES", s_none)
        self.assertIn("[coverage]", s_none)

    def test_build_radar_shelf_directory_and_core_check(self) -> None:
        for i in range(1, 7):
            day = f"2026-12-0{i}"
            (self.vault / "02-Projects" / f"proj-{i}.md").write_text(
                f"---\ntitle: Project {i}\nstatus: active\nlast_touched: {day}\nsummary: Summary for project {i}\n---\n\nBody {i}.\n",
                encoding="utf-8",
            )
        out = run_script("memory_tool.py", ["build-radar", "--top", "5"], env=self.env).stdout
        self.assertIn("shown=5 total=6 shelved=1", out)
        self.assertIn("fts=files:", out)
        radar_txt = (self.vault / "00-Radar.md").read_text(encoding="utf-8")
        self.assertIn("Project 6", radar_txt)
        # Shelved Project 1 is listed concisely in the shelf directory so the model knows it exists
        self.assertIn("`proj-1` (Project 1)", radar_txt)
        self.assertIn("1 additional project(s)", radar_txt)

        cc_ok = run_script("memory_tool.py", ["core-check"], env=self.env)
        self.assertEqual(cc_ok.returncode, 0)
        self.assertIn("state=OK", cc_ok.stdout)

        (self.vault / "00-Core.md").write_text("x" * 850, encoding="utf-8")
        cc_over = run_script("memory_tool.py", ["core-check"], env=self.env, check=False)
        self.assertEqual(cc_over.returncode, 2)
        self.assertIn("OVER_LIMIT", cc_over.stdout)

    def test_candidate_lifecycle_and_gc(self) -> None:
        r1 = run_script(
            "memory_tool.py",
            [
                "candidate-record", "--id", "eng-uv", "--category", "engineering",
                "--scope", "global", "--action", "add",
                "--rule", "Use uv for Python dependencies", "--evidence", "always use uv",
                "--session", "s1", "--date", "2026-12-01",
            ],
            env=self.env,
        ).stdout
        self.assertIn("CREATED: id=eng-uv status=observing", r1)

        r2 = run_script(
            "memory_tool.py",
            [
                "candidate-record", "--id", "eng-uv", "--category", "engineering",
                "--rule", "Use uv for Python dependencies", "--session", "s2", "--date", "2026-12-01",
            ],
            env=self.env,
        ).stdout
        self.assertIn("UPDATED: id=eng-uv status=observing days=1 sessions=2", r2)

        r3 = run_script(
            "memory_tool.py",
            [
                "candidate-record", "--id", "eng-uv", "--category", "engineering",
                "--rule", "Use uv for Python dependencies", "--session", "s3", "--date", "2026-12-02",
            ],
            env=self.env,
        ).stdout
        self.assertIn("PROMOTED_TO_READY: id=eng-uv status=ready days=2 sessions=3", r3)

        ss = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "c_hint", "isSubagent": False}, env=self.env).stdout
        )
        self.assertIn("eng-uv", ss["injectSteps"][0]["systemMessage"]["systemMessage"])

        run_script("memory_tool.py", ["candidate-decide", "--id", "eng-uv", "--decision", "snooze", "--days", "7"], env=self.env)
        ss2 = json.loads(
            run_script("session_start.py", stdin_obj={"conversationId": "c_hint2", "isSubagent": False}, env=self.env).stdout
        )
        self.assertNotIn("eng-uv", ss2["injectSteps"][0]["systemMessage"]["systemMessage"])

        run_script(
            "memory_tool.py",
            ["candidate-decide", "--id", "eng-uv", "--decision", "dismiss", "--date", "2026-12-03", "--days", "60"],
            env=self.env,
        )
        r_cool = run_script(
            "memory_tool.py",
            ["candidate-record", "--id", "eng-uv", "--rule", "Use uv for Python dependencies", "--session", "s4", "--date", "2026-12-10"],
            env=self.env,
        ).stdout
        self.assertIn("SKIPPED_DISMISSED_COOLDOWN", r_cool)

        run_script(
            "memory_tool.py",
            ["candidate-record", "--id", "stale-1", "--rule", "One-off remark", "--session", "s9", "--date", "2026-11-01"],
            env=self.env,
        )
        gc_out = run_script("memory_tool.py", ["candidate-gc", "--date", "2026-12-10"], env=self.env).stdout
        self.assertIn("removed_observing=1", gc_out)

    def test_decay_revive_inbox_dump_clear_and_backup(self) -> None:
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

        run_script("memory_tool.py", ["touch", "99-Archive/old-demo.md"], env=self.env)
        out2 = run_script("memory_tool.py", ["touch", "99-Archive/old-demo.md"], env=self.env).stdout
        self.assertIn("REVIVED", out2)
        self.assertTrue(stale.exists())

        out_dir = self.tmp / "backups"
        zpath = Path(run_script("memory_tool.py", ["pack-backup", "--out-dir", str(out_dir)], env=self.env).stdout.strip())
        self.assertTrue(zpath.is_file())
        with zipfile.ZipFile(zpath) as zf:
            names = zf.namelist()
            self.assertIn("_persona/RESTORE.md", names)
            self.assertIn("00-Core.md", names)
            self.assertIn("00-Radar.md", names)
            self.assertIn("01-Profile/facts.md", names)

    def test_disposable_sentinel_legacy_compat_and_installer(self) -> None:
        plugins_dir = self.tmp / "plugins_out"
        legacy_dir1 = plugins_dir / "agy-hippocampus"
        legacy_dir2 = plugins_dir / "night-index"
        for ld in (legacy_dir1, legacy_dir2):
            ld.mkdir(parents=True, exist_ok=True)
            (ld / "plugin.json").write_text("{}", encoding="utf-8")

        inst1 = run_script("install.py", ["--plugins-dir", str(plugins_dir), "--no-init-vault"], env=self.env).stdout
        self.assertIn("--cleanup-legacy", inst1)
        installed = plugins_dir / "agy-cortex"
        self.assertTrue((installed / "scripts" / "fts_index.py").is_file())
        self.assertTrue((installed / "vault-template" / "01-Profile" / "facts.md").is_file())

        inst2 = run_script("install.py", ["--plugins-dir", str(plugins_dir), "--no-init-vault", "--cleanup-legacy"], env=self.env).stdout
        self.assertIn("Removed legacy plugin directory", inst2)
        self.assertFalse(legacy_dir1.exists())
        self.assertFalse(legacy_dir2.exists())

        for legacy_var in ("NIGHT_INDEX_VAULT", "AGY_MEMORY_VAULT"):
            legacy_vault = self.tmp / f"legacy_{legacy_var.lower()}"
            legacy_env = dict(os.environ, **{legacy_var: str(legacy_vault)})
            legacy_env.pop("AGY_CORTEX_VAULT", None)
            if legacy_var == "AGY_MEMORY_VAULT":
                legacy_env.pop("NIGHT_INDEX_VAULT", None)
            run_script("memory_tool.py", ["init"], env=legacy_env)
            self.assertTrue((legacy_vault / "00-Core.md").is_file())

        art_dir = self.tmp / "artifact_conv_sentinel"
        disp_dir = art_dir / "scratch" / "_disposable"
        transcript = self.tmp / "transcript_sentinel.jsonl"
        art_dir.mkdir(parents=True, exist_ok=True)
        transcript.write_text(
            json.dumps({"step_index": 1, "type": "USER_INPUT", "created_at": "2026-12-31T10:00:00Z", "content": "<USER_REQUEST>Build report</USER_REQUEST>"}) + "\n"
            + json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": "2026-12-31T10:00:05Z", "content": "Report ready."}) + "\n",
            encoding="utf-8",
        )
        base_ev = {
            "conversationId": "conv-sent-v41",
            "isSubagent": False,
            "transcriptPath": str(transcript),
            "artifactDirectoryPath": str(art_dir),
            "workspacePaths": [],
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        }

        r1 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r1, {})

        disp_dir.mkdir(parents=True, exist_ok=True)
        f_a = disp_dir / "preview.png"
        f_a.write_bytes(b"png123")
        r2 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r2.get("decision"), "continue")
        self.assertIn("scratch/_disposable/", r2.get("reason", ""))

        r3 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r3, {})

        f_a.unlink()
        r4 = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=self.env).stdout)
        self.assertEqual(r4, {})

        for var in ("AGY_CORTEX_DISPOSABLE_SENTINEL", "NIGHT_INDEX_DISPOSABLE_SENTINEL", "AGY_DISPOSABLE_SENTINEL"):
            f_a.write_bytes(b"png123")
            off_env = dict(self.env, **{var: "0"})
            r_off = json.loads(run_script("stop_capture.py", stdin_obj=base_ev, env=off_env).stdout)
            self.assertEqual(r_off, {})


if __name__ == "__main__":
    unittest.main()
