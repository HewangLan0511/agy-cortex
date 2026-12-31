#!/usr/bin/env python3
"""Pure-copy installer / uninstaller for Agy Cortex (agy-cortex v4.0).
Python stdlib only. Never deletes your Obsidian memory vault on uninstall.
Supports seamless migration from legacy `night-index` and `agy-hippocampus` installations.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN_NAME = "agy-cortex"
LEGACY_PLUGIN_NAMES = ("night-index", "agy-hippocampus")
RUNTIME_ITEMS = [
    "plugin.json",
    "hooks.json",
    "rules",
    "skills",
    "scripts",
    "references",
    "templates",
    "vault-template",
    "LICENSE",
]


def default_plugins_dir() -> Path:
    return Path.home() / ".gemini" / "config" / "plugins"


def resolve_default_vault() -> Path:
    for var in ("AGY_CORTEX_VAULT", "NIGHT_INDEX_VAULT", "AGY_MEMORY_VAULT"):
        val = os.environ.get(var, "").strip()
        if val:
            return Path(val).expanduser()
    preferred = Path.home() / "AgyCortex"
    if preferred.exists():
        return preferred
    for legacy in (Path.home() / "NightIndex", Path.home() / "AgyMemory"):
        if legacy.exists():
            return legacy
    return preferred


def _remove_dir_or_link(target: Path) -> None:
    if target.is_symlink():
        target.unlink()
    elif target.exists():
        shutil.rmtree(target)


def install(
    repo_root: Path,
    plugins_dir: Path,
    init_vault: bool,
    vault_override: str | None,
    cleanup_legacy: bool = False,
) -> int:
    target = plugins_dir / PLUGIN_NAME
    plugins_dir.mkdir(parents=True, exist_ok=True)

    if target.exists() or target.is_symlink():
        _remove_dir_or_link(target)

    target.mkdir(parents=True, exist_ok=True)
    for item in RUNTIME_ITEMS:
        src = repo_root / item
        if not src.exists():
            continue
        dest = target / item
        if src.is_dir():
            shutil.copytree(
                src,
                dest,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
        else:
            shutil.copy2(src, dest)

    print(f"Installed {PLUGIN_NAME} -> {target}")

    for legacy_name in LEGACY_PLUGIN_NAMES:
        legacy_target = plugins_dir / legacy_name
        if legacy_target.exists() or legacy_target.is_symlink():
            if cleanup_legacy:
                _remove_dir_or_link(legacy_target)
                print(f"Removed legacy plugin directory: {legacy_target} (your vault was NOT touched)")
            else:
                print(
                    f"Notice: legacy plugin still exists at {legacy_target}. "
                    "Re-run with --cleanup-legacy to remove it and avoid duplicate hooks."
                )

    if init_vault:
        env = dict(os.environ)
        if vault_override:
            env["AGY_CORTEX_VAULT"] = vault_override
        subprocess.run(
            [sys.executable, str(target / "scripts" / "memory_tool.py"), "init"],
            env=env,
            check=True,
        )

    return 0


def uninstall(plugins_dir: Path, cleanup_legacy: bool = False) -> int:
    target = plugins_dir / PLUGIN_NAME
    removed_any = False
    if target.exists() or target.is_symlink():
        _remove_dir_or_link(target)
        print(f"Uninstalled {PLUGIN_NAME} from {target} (your memory vault was NOT touched).")
        removed_any = True
    else:
        print(f"Not installed: {target}")

    if cleanup_legacy:
        for legacy_name in LEGACY_PLUGIN_NAMES:
            legacy_target = plugins_dir / legacy_name
            if legacy_target.exists() or legacy_target.is_symlink():
                _remove_dir_or_link(legacy_target)
                print(f"Removed legacy {legacy_name} from {legacy_target} (your memory vault was NOT touched).")
                removed_any = True
    return 0 if removed_any or not target.exists() else 1


def status(plugins_dir: Path) -> int:
    target = plugins_dir / PLUGIN_NAME
    vault = resolve_default_vault()
    print(f"Plugin path : {target} ({'INSTALLED' if target.exists() else 'NOT INSTALLED'})")
    for legacy_name in LEGACY_PLUGIN_NAMES:
        legacy_target = plugins_dir / legacy_name
        if legacy_target.exists() or legacy_target.is_symlink():
            print(f"Legacy path : {legacy_target} (PRESENT — pass --cleanup-legacy to remove)")
    print(f"Vault path  : {vault} ({'EXISTS' if vault.exists() else 'NOT INITIALIZED'})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Install or uninstall Agy Cortex (agy-cortex)")
    parser.add_argument("--plugins-dir", default=str(default_plugins_dir()), help="Target Antigravity plugins directory")
    parser.add_argument(
        "--vault",
        default=None,
        help="Optional vault path to initialize (defaults to $AGY_CORTEX_VAULT, legacy $NIGHT_INDEX_VAULT / $AGY_MEMORY_VAULT, ~/AgyCortex, or existing ~/NightIndex / ~/AgyMemory)",
    )
    parser.add_argument("--no-init-vault", action="store_true", help="Skip seeding the Obsidian memory vault")
    parser.add_argument("--uninstall", action="store_true", help="Remove plugin files (keeps memory vault intact)")
    parser.add_argument("--cleanup-legacy", action="store_true", help="Also remove legacy night-index / agy-hippocampus plugin directories")
    parser.add_argument("--status", action="store_true", help="Show install and vault status")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    plugins_dir = Path(args.plugins_dir).expanduser()

    if args.status:
        return status(plugins_dir)
    if args.uninstall:
        return uninstall(plugins_dir, cleanup_legacy=args.cleanup_legacy)
    return install(
        repo_root,
        plugins_dir,
        init_vault=not args.no_init_vault,
        vault_override=args.vault,
        cleanup_legacy=args.cleanup_legacy,
    )


if __name__ == "__main__":
    sys.exit(main())
