#!/usr/bin/env python3
"""Cross-platform installer for SGA Workflow v6 (macOS, Linux, Windows)."""

import argparse
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent
ASSET_FILES = ("RULES.md", "models.json", "atlas.json", "VERSION")
ASSET_DIRS = ("bots", "templates")


def _remove_path(target: Path) -> None:
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)


def _link_or_copy(src: Path, dst: Path, *, copy_mode: bool) -> str:
    if dst.exists() or dst.is_symlink():
        _remove_path(dst)
    if copy_mode:
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
        return "copy"
    try:
        os.symlink(src, dst, target_is_directory=src.is_dir())
        return "symlink"
    except OSError:
        if sys.platform == "win32" and src.is_dir():
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(dst), str(src)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if proc.returncode == 0:
                return "junction"
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
        return "copy-fallback"


def render_skill(skill_dest: Path) -> str:
    """The installed SKILL.md text. `atlas doctor` imports this so installer and drift check agree."""
    return (KIT_ROOT / "skills" / "atlas" / "SKILL.md").read_text(encoding="utf-8").replace("__SKILL_DIR__", str(skill_dest))


def install(
    *,
    force: bool = False,
    copy_mode: bool = False,
    skill_dest: Path = Path.home() / ".agents" / "skills" / "atlas",
    bin_dest: Path = Path.home() / ".local" / "bin",
    skip_doctor: bool = False,
) -> int:
    print(f"Installing SGA Workflow v6 from: {KIT_ROOT}")
    atlas_bin = KIT_ROOT / "bin" / "atlas"
    if sys.platform != "win32":
        atlas_bin.chmod(atlas_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    bin_dest.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        cli_link = bin_dest / "atlas.cmd"
        if cli_link.exists() or cli_link.is_symlink():
            if not force:
                print(f"ERROR: {cli_link} already exists. Re-run with --force to overwrite.", file=sys.stderr)
                return 1
            _remove_path(cli_link)
        cli_link.write_text(
            "@echo off\r\n"
            "setlocal\r\n"
            "where py >nul 2>nul\r\n"
            f'if %ERRORLEVEL%==0 (py -3 "{atlas_bin}" %* & exit /b %ERRORLEVEL%)\r\n'
            f'python "{atlas_bin}" %*\r\n'
            "exit /b %ERRORLEVEL%\r\n",
            encoding="utf-8",
        )
        print(f"  Installed CLI:   {cli_link} -> {atlas_bin}")
    else:
        cli_link = bin_dest / "atlas"
        if cli_link.exists() or cli_link.is_symlink():
            if not force:
                print(f"ERROR: {cli_link} already exists. Re-run with --force to overwrite.", file=sys.stderr)
                return 1
            _remove_path(cli_link)
        os.symlink(atlas_bin, cli_link)
        print(f"  Linked CLI:      {cli_link} -> {atlas_bin}")

    skill_dest.mkdir(parents=True, exist_ok=True)
    modes = set()
    for name in ASSET_FILES:
        src = KIT_ROOT / name
        if src.exists():
            modes.add(_link_or_copy(src, skill_dest / name, copy_mode=copy_mode))
    for name in ASSET_DIRS:
        src = KIT_ROOT / name
        if src.is_dir():
            modes.add(_link_or_copy(src, skill_dest / name, copy_mode=copy_mode))

    (skill_dest / "SKILL.md").write_text(render_skill(skill_dest), encoding="utf-8")
    print(f"  Installed skill: {skill_dest / 'SKILL.md'} (assets: {', '.join(sorted(modes))})")

    path_entries = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    if str(bin_dest) not in path_entries:
        print(f"\nNOTE: Add {bin_dest} to your PATH if 'atlas' is not found.")

    if not skip_doctor:
        print("\nRunning diagnostics (atlas doctor)...")
        proc = subprocess.run([sys.executable, str(atlas_bin), "doctor"])
        return proc.returncode
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Install SGA Workflow v6")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing CLI install")
    parser.add_argument("--copy", action="store_true", dest="copy_mode", help="Copy skill assets instead of symlinking")
    parser.add_argument("--skill-dir", type=Path, default=Path.home() / ".agents" / "skills" / "atlas")
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local" / "bin")
    parser.add_argument("--skip-doctor", action="store_true")
    args = parser.parse_args()
    return install(
        force=args.force,
        copy_mode=args.copy_mode,
        skill_dest=args.skill_dir,
        bin_dest=args.bin_dir,
        skip_doctor=args.skip_doctor,
    )


if __name__ == "__main__":
    sys.exit(main())
