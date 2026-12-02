#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过 GitHub git-data API 原子发布一批文件到 JACKYwyj/fars-dashboard。

为什么不用 git push：本机 git clone/fetch 大包传输会卡死（实测 clone --depth 1
挂住 2 分钟无输出），但 api.github.com 与 `git ls-remote` 正常。
所以走 API 路径：blob → tree(base_tree=当前 HEAD tree) → commit → PATCH refs。

用法：python3 push_gitdata.py <file1> <file2> ... （相对本地仓库根）
环境变量：
  FARS_LOCAL  本地仓库根（默认 tools/fars-dashboard）
  FARS_REMOTE  远端 repo（默认 JACKYwyj/fars-dashboard）
  FARS_MSG    提交信息
"""
import base64
import json
import os
import subprocess
import sys

LOCAL = os.environ.get("FARS_LOCAL", os.path.expanduser(
    "~/.openclaw/workspace/tools/fars-dashboard"))
REMOTE = os.environ.get("FARS_REMOTE", "JACKYwyj/fars-dashboard")
MSG = os.environ.get("FARS_MSG", "chore: 更新 FARS Dashboard")

# 本地文件 → 远端路径 的映射（个别文件源位置不同）
OVERRIDE = {
    ".gitignore": "/tmp/new_gitignore.txt",
}


def gh(args, stdin=None, method=None):
    """调 gh api。

    ⚠️ 两个坑：
    1. 必须显式给 method：即使传了 body，`gh api` 默认仍是 GET ——
       POST /git/blobs 用 GET 调会 404 Not Found（路由不匹配，不是权限问题）。
    2. 传 body 必须用 `--input -`（从 stdin 读）；只给 subprocess 传 stdin
       而不加 --input，gh 会忽略它 → 请求体为空 → 422 Validation Failed。
    """
    cmd = ["gh", "api"]
    if method:
        cmd += ["-X", method]
    if stdin is not None:
        cmd += ["--input", "-"]
    cmd += args
    r = subprocess.run(cmd, capture_output=True, text=True, input=stdin)
    if r.returncode != 0:
        raise RuntimeError("gh api 失败: %s\n%s" % (args, r.stderr[:600]))
    return r.stdout


def main():
    files = sys.argv[1:]
    if not files:
        print("用法: push_gitdata.py <file...>")
        return 1

    head = json.loads(gh(["repos/%s/commits/main" % REMOTE]))
    head_sha = head["sha"]
    # base_tree 直接取 commit 里的 tree sha —— 不要用 git/trees/<commit_sha>
    # 去反查：那个端点对 commit sha 返回的是 tree 对象本身（顶层就有 sha），
    # 没有 {"tree": {"sha": ...}} 的嵌套，取错会 TypeError。
    base_tree = head["commit"]["tree"]["sha"]
    print("远端 HEAD: %s" % head_sha[:10])
    print("base tree: %s\n" % base_tree[:10])

    entries = []
    for rel in files:
        src = OVERRIDE.get(rel) or os.path.join(LOCAL, rel)
        if not os.path.exists(src):
            print("  ❌ 缺文件: %s" % rel)
            return 1
        data = open(src, "rb").read()
        blob = json.loads(gh(["repos/%s/git/blobs" % REMOTE], stdin=json.dumps({
            "content": base64.b64encode(data).decode(), "encoding": "base64"}),
            method="POST"))
        entries.append({"path": rel, "mode": "100644",
                        "type": "blob", "sha": blob["sha"]})
        print("  ✅ blob %-42s %9d B  %s" % (rel, len(data), blob["sha"][:10]))

    # 组装 tree：base_tree 上叠加本次变更（base_tree 已含其余全部文件）
    tree = json.loads(gh(["repos/%s/git/trees" % REMOTE], stdin=json.dumps({
        "base_tree": base_tree, "tree": entries}), method="POST"))
    print("\ntree: %s (新增/更新 %d 个)" % (tree["sha"][:10], len(entries)))

    commit = json.loads(gh(["repos/%s/git/commits" % REMOTE], stdin=json.dumps({
        "message": MSG, "tree": tree["sha"], "parents": [head_sha]}), method="POST"))
    print("commit: %s" % commit["sha"][:10])

    ref = json.loads(gh(["repos/%s/git/refs/heads/main" % REMOTE, "-X", "PATCH",
                         "-f", "sha=" + commit["sha"]]))
    print("ref 更新: %s" % ref["object"]["sha"][:10])
    print("\n✅ 发布完成  https://github.com/%s/commit/%s" % (REMOTE, commit["sha"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
