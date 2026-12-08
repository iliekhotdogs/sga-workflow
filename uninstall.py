#!/usr/bin/env python3
"""Cross-platform uninstaller for SGA Workflow v6."""

import argparse
import shutil
import sys
from pathlib import Path


def uninstall(
    skill_dest: Path = Path.home() / ".agents" / "skills" / "atlas",
    bin_dest: Path = Path.home() / ".local" / "bin",
) -> int:
    for name in ("atlas", "atlas.cmd"):
        target = bin_dest / name
        if target.exists() or target.is_symlink():
            target.unlink()
            print(f"Removed {target}")
    if skill_dest.is_symlink():
        skill_dest.unlink()
        print(f"Removed {skill_dest}")
    elif skill_dest.is_dir():
        shutil.rmtree(skill_dest)
        print(f"Removed {skill_dest}")
    print("SGA Workflow uninstalled.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Uninstall SGA Workflow v6")
    parser.add_argument("--skill-dir", type=Path, default=Path.home() / ".agents" / "skills" / "atlas")
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local" / "bin")
    args = parser.parse_args()
    return uninstall(skill_dest=args.skill_dir, bin_dest=args.bin_dir)


if __name__ == "__main__":
    sys.exit(main())
