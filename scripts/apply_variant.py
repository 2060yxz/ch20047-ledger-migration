#!/usr/bin/env python3
"""把指定变体（solution/ref 或 solution/variant-b）覆盖到 env/，或还原出厂基线。

用法:
    python3 scripts/apply_variant.py ref
    python3 scripts/apply_variant.py variant-b
    python3 scripts/apply_variant.py --restore
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ENV_SRC = REPO / "env/src"
BACKUP = REPO / "env/.baseline-backup"
VARIANTS = {"ref": REPO / "solution/ref/src", "variant-b": REPO / "solution/variant-b/src"}


def apply(name: str):
    src = VARIANTS[name]
    if not BACKUP.exists():
        shutil.copytree(ENV_SRC, BACKUP)
        print(f"出厂基线已备份到 {BACKUP}")
    for item in src.rglob("*"):
        if item.is_dir():
            continue
        rel = item.relative_to(src)
        dst = ENV_SRC / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, dst)
        print(f"覆盖 {rel}")


def restore():
    if not BACKUP.exists():
        print("没有出厂基线备份可还原。", file=sys.stderr)
        return 1
    shutil.rmtree(ENV_SRC)
    shutil.copytree(BACKUP, ENV_SRC)
    print("已还原出厂基线。")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("variant", nargs="?", choices=sorted(VARIANTS))
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    if args.restore:
        return restore()
    if not args.variant:
        parser.error("需要指定变体名或 --restore")
    apply(args.variant)
    return 0


if __name__ == "__main__":
    sys.exit(main())
