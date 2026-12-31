#!/usr/bin/env python3
"""把参考解覆盖到工作区（用于验证「参考解能通过判分器」）。

用法:
    python3 scripts/apply_reference.py            # 覆盖到 env/
    python3 scripts/apply_reference.py --restore  # 还原出厂基线
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
REF = REPO / "solution/ref/src"
ENV_SRC = REPO / "env/src"
BACKUP = REPO / "env/.baseline-backup"


def apply():
    if BACKUP.exists():
        print("已存在出厂基线备份，跳过备份。")
    else:
        BACKUP.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ENV_SRC, BACKUP)
        print(f"出厂基线已备份到 {BACKUP}")

    for src in REF.rglob("*"):
        if src.is_dir():
            continue
        rel = src.relative_to(REF)
        dst = ENV_SRC / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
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
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    if args.restore:
        return restore()
    apply()
    return 0


if __name__ == "__main__":
    sys.exit(main())
