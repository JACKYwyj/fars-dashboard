#!/usr/bin/env python3
"""把 FARS_Research 的状态文件镜像到 workspace，供 launchd 常驻的看板读取。

macOS TCC 不允许 launchd 进程直接读 ~/Desktop，但用户的 shell 可以。
所以：用户级同步进程（能读 Desktop）负责复制，看板只读镜像。
复制是单向的（Desktop → mirror），steering 走另一条路（看板 → Desktop）。
"""

import os
import shutil
import time

BASE = os.path.expanduser("~/Desktop/FARS_Research")
MIRROR = os.path.expanduser("~/.openclaw/workspace/tools/fars-dashboard/state")

FILES = [
    "_进度追踪.json",
    "_已完成.txt",
    "_PDF校验清单.csv",
    "_引用核验总报告.md",
]


def main():
    os.makedirs(MIRROR, exist_ok=True)
    while True:
        for name in FILES:
            src = os.path.join(BASE, name)
            if not os.path.isfile(src):
                continue
            dst = os.path.join(MIRROR, name)
            try:
                shutil.copy2(src, dst)
            except Exception:
                pass
        time.sleep(20)


if __name__ == "__main__":
    main()
