#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""比对本地 tools/fars-dashboard 与远端 JACKYwyj/fars-dashboard 的内容差异。

git clone/fetch 在本机超时（记忆记录），所以用 GitHub API 取远端 tree 的
blob sha，与本地 `git hash-object` 对比 —— git blob sha 就是内容哈希，
sha 相同即内容完全一致，不依赖 git 传输通道。

用法：python3 diff_remote.py [本地目录]
"""
import json
import os
import subprocess
import sys

LOCAL = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser(
    "~/.openclaw/workspace/tools/fars-dashboard")
REPO = "JACKYwyj/fars-dashboard"

# 不入库的本地内容（与远端 .gitignore 保持一致）
IGNORE_DIRS = {".git", "state", "state-test", ".build", "dist", "__pycache__",
               "backup", "backups", "build", "logs", ".venv", "venv",
               "node_modules", ".pytest_cache"}
IGNORE_EXT = {".npz", ".pyc", ".pyo", ".bak", ".tmp", ".log"}
IGNORE_PREFIX = ("index.html.bak", "server.py.bak", "patch_", "probe_",
                  "record_demo", "make_demo_panel", "ocr_frames")


def local_files():
    out = {}
    for root, dirs, files in os.walk(LOCAL):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS
                   and not d.endswith(".dist-info")
                   and not d.endswith(".egg-info")]
        rel_root = os.path.relpath(root, LOCAL)
        if rel_root == ".":
            rel_root = ""
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.join(rel_root, fn) if rel_root else fn
            ext = os.path.splitext(fn)[1]
            if ext in IGNORE_EXT or fn.endswith(".bak"):
                continue
            if any(fn.startswith(p) for p in IGNORE_PREFIX):
                continue
            if "/assets/kanshan/" in "/" + rel:
                pass  # 资源照常比对
            out[rel] = full
    return out


def git_hash(path):
    r = subprocess.run(["git", "hash-object", path],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return r.stdout.strip()


def main():
    tree = json.loads(subprocess.run(
        ["gh", "api", f"repos/{REPO}/git/trees/main?recursive=1"],
        capture_output=True, text=True).stdout)
    remote = {}
    for e in tree["tree"]:
        if e["type"] == "blob":
            remote[e["path"]] = e["sha"]

    loc = local_files()
    print("远端文件: %d | 本地候选: %d\n" % (len(remote), len(loc)))

    same, diff, only_local, only_remote = [], [], [], []

    for rel, path in sorted(loc.items()):
        h = git_hash(path)
        if h is None:
            continue
        if rel in remote:
            (same if remote[rel] == h else diff).append(rel)
        else:
            only_local.append(rel)

    for rel in remote:
        if rel not in loc:
            only_remote.append(rel)

    print("=== 内容不同（需发布）: %d ===" % len(diff))
    for rel in diff:
        size = os.path.getsize(loc[rel])
        print("   M %-46s %8d B" % (rel, size))
    print("\n=== 仅本地有（未入库，需判断是否该发）: %d ===" % len(only_local))
    for rel in only_local:
        size = os.path.getsize(loc[rel])
        print("   A %-46s %8d B" % (rel, size))
    print("\n=== 仅远端有（本地已删）: %d ===" % len(only_remote))
    for rel in only_remote:
        print("   D %s" % rel)
    print("\n一致: %d" % len(same))


if __name__ == "__main__":
    main()
