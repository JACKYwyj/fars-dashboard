#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FARS 论文 → 飞书云文档 同步器。

owner 指令（2026-12-01 03:22）：
  「在飞书云文档建立文件夹 每一次更新完同步更新文件夹的每个文章」
  → 建一个飞书文件夹，里面放 10 篇论文的云文档；
    以后每次论文更新完，自动把**该篇**（以及全文件夹）同步到云端。

设计要点：
  1. **映射落盘** `<MIRROR>/feishu_sync.json`：
     {folder_token, docs: {"<code>__<topic>": {doc_token, url, title, sha, updatedAt}}}
     ⇒ 每次同步先读映射，已有的 doc **清空重写**（write_markdown），
        新的才 create。这样「每次更新完同步更新」= 幂等覆盖，不产生重复文档。
  2. **正文来源用 build 镜像**（state/papers/<code>__<topic>.build.json）
     —— 构建器写的完整正文（parts），不碰 Desktop（TCC 安全）。
  3. **同步触发点**：
     - 手动：python3 sync_to_feishu.py            （全量同步 10 篇）
     - 自动：build_worker 每次构建成功后调用（增量同步该篇）
     - 夜间：nightly_queue.sh 跑完批次后调用（全量）
  4. **sha 判重**：内容没变就不重写（省 API 配额，也避免无谓刷新时间戳）。
"""
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fsapi  # noqa: E402

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
DASH = os.path.join(WORKSPACE, "tools", "fars-dashboard")
MIRROR = os.environ.get("FARS_MIRROR") or os.path.join(DASH, "state")
MAP_FILE = os.path.join(MIRROR, "feishu_sync.json")
KEEP_FILE = os.path.join(MIRROR, "keep10.json")
FOLDER_NAME = "FARS 论文"


# --------------------------------------------------------------- 映射
def load_map():
    try:
        d = json.load(open(MAP_FILE, encoding="utf-8"))
    except Exception:
        d = {}
    d.setdefault("folder_token", "")
    d.setdefault("folder_url", "")
    d.setdefault("docs", {})
    return d


def save_map(m):
    os.makedirs(MIRROR, exist_ok=True)
    tmp = MAP_FILE + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    os.replace(tmp, MAP_FILE)


# ---- 并发锁 ----
# ⚠️ 2026-12-01 03:40 修：build_worker 的单篇增量同步与夜间全量同步会**并发**跑，
#   两者都「读映射 → 改 → 写映射」→ 后写的把先写的覆盖掉
#   （实测：updatedAt 出现「倒退」，因为旧 sha 的那次后写、覆盖了新记录）。
#   ⇒ 用文件锁串行化「读-改-写」整个事务。
import fcntl


class _MapLock(object):
    """跨进程文件锁（fcntl.flock）。"""

    def __init__(self, path):
        self.path = path + ".lock"
        self.fh = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.fh = open(self.path, "a+")
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        try:
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        finally:
            self.fh.close()
            self.fh = None
        return False


def keep_pairs():
    try:
        d = json.load(open(KEEP_FILE, encoding="utf-8")) or {}
        return [(p.get("code"), p.get("topic")) for p in (d.get("papers") or [])
                if p.get("code") and p.get("topic")]
    except Exception:
        return []


# --------------------------------------------------------------- 正文渲染
def render_markdown(code, topic, bj):
    """build 镜像 → markdown（给飞书文档用）。

    ⚠️ 飞书 docx 写入不支持 Markdown 表格 → 表格转成**列表**，
       否则整篇文档会因为表格语法失败或错位。
    """
    spec = bj.get("spec") or {}
    parts = bj.get("parts") or {}
    meta = bj.get("meta") or {}

    title = meta.get("title") or "%s %s" % (code, topic)
    L = []
    L.append("# %s" % title)
    L.append("")
    L.append("> 编号：%s ｜ 主题：%s ｜ 预测期：%s 个月"
             % (code, topic, spec.get("horizon")))
    L.append("> 样本：%s ｜ 观测数 N=%s ｜ 因子：%s"
             % (spec.get("est_span") or "—", spec.get("est_n") or "—",
                "、".join(spec.get("xs") or []) or "—"))
    # ⚠️ 同步时间戳**不进正文** —— 否则每次渲染 sha 都变 → 幂等判重失效
    #   （实测：第二次同步明明内容没变，却全部重写了一遍）。
    #   时间戳只放进同步元信息（rec.updatedAt），不写进文档正文。
    L.append("")

    def add(key, label):
        v = parts.get(key)
        if isinstance(v, (list, tuple)):
            v = "\n\n".join([x for x in v if isinstance(x, str)])
        if not isinstance(v, str) or not v.strip():
            return
        L.append("## %s" % label)
        L.append("")
        for para in [p.strip() for p in v.split("\n\n") if p.strip()]:
            L.append(para)
            L.append("")

    add("abstract", "摘要")
    add("intro", "引言")
    add("intro_paras", "引言（续）")
    add("lit_intro", "文献综述")
    add("lit_paras", "文献综述（续）")
    add("data_desc", "数据与变量")
    add("method_paras", "研究设计")
    add("results_head", "实证结果")
    add("result_paras", "实证结果（续）")
    add("robust_head", "稳健性检验")
    add("robust_paras", "稳健性检验（续）")
    add("conclusion", "结论")
    add("conclusion_paras", "结论（续）")

    # 参考文献
    refs = bj.get("refs") or []
    if refs:
        L.append("## 参考文献")
        L.append("")
        for r in refs:
            if isinstance(r, str):
                L.append("- %s" % r)
            elif isinstance(r, dict):
                L.append("- %s" % (r.get("text") or r.get("title") or ""))
        L.append("")

    # 图表说明（PNG 本体不上云，列清单 + 口径）
    # ⚠️ build 镜像里 figures 是**整数**（图数），不是列表 → 不能直接迭代。
    #   图表文件名清单从项目目录的 03_图表/manifest.json 取（构建器写的）。
    figs = bj.get("figures")
    if isinstance(figs, int):
        figs = []
    fig_names = []
    try:
        mf = json.load(open(os.path.join(
            bj.get("project") or "", "03_图表", "manifest.json"), encoding="utf-8"))
        for f in (mf.get("figures") or []):
            if isinstance(f, dict):
                fig_names.append(f.get("file") or f.get("name"))
            else:
                fig_names.append(str(f))
    except Exception:
        pass
    if fig_names:
        L.append("## 图表清单")
        L.append("")
        for fn in fig_names:
            if fn:
                L.append("- %s" % fn)
        L.append("")
    return "\n".join(L)


# --------------------------------------------------------------- 同步
def ensure_folder(m):
    if m.get("folder_token"):
        return m["folder_token"]
    d = fsapi.create_folder(FOLDER_NAME, None)
    m["folder_token"] = d.get("token") or ""
    m["folder_url"] = d.get("url") or ""
    save_map(m)
    return m["folder_token"]


def sync_one(code, topic, m=None, force=False, verbose=True):
    """同步单篇。返回 (ok, msg)。

    ⚠️ 整个「读映射 → 比对 → 写文档 → 写映射」都在**文件锁**内，
       否则与夜间全量同步并发时会互相覆盖映射（实测 updatedAt 倒退）。
    """
    with _MapLock(MAP_FILE):
        return _sync_one_locked(code, topic, m, force, verbose)


def _sync_one_locked(code, topic, m, force, verbose):
    bj_path = os.path.join(MIRROR, "papers", "%s__%s.build.json" % (code, topic))
    try:
        bj = json.load(open(bj_path, encoding="utf-8"))
    except Exception as e:
        return False, "读 build 镜像失败: %s" % e

    if m is None:
        m = load_map()
    md = render_markdown(code, topic, bj)
    sha = hashlib.sha256(md.encode("utf-8")).hexdigest()[:16]
    key = "%s__%s" % (code, topic)
    rec = (m.get("docs") or {}).get(key) or {}

    if not force and rec.get("sha") == sha:
        if verbose:
            print("  = %s 内容未变，跳过" % key)
        return True, "unchanged"

    folder = ensure_folder(m)
    title = "%s %s" % (code, topic)
    doc_id = rec.get("doc_token")
    try:
        if doc_id:
            n = fsapi.write_markdown(doc_id, md)
            msg = "更新 %d 块" % n
        else:
            doc_id = fsapi.create_doc(title, folder, md)
            msg = "新建文档"
    except Exception as e:
        return False, "写飞书失败: %s" % str(e)[:200]

    rec = {"doc_token": doc_id, "title": title, "sha": sha,
           "updatedAt": int(time.time() * 1000),
           "chars": len(md)}
    try:
        fsapi.grant_edit(doc_id)
    except Exception:
        pass
    m.setdefault("docs", {})[key] = rec
    save_map(m)
    if verbose:
        print("  ✅ %s → %s（%s, %d 字）" % (key, msg, rec.get("updatedAt"), len(md)))
    return True, msg


def sync_all(force=False, verbose=True):
    m = load_map()
    ensure_folder(m)
    pairs = keep_pairs()
    ok, bad = 0, []
    for code, topic in pairs:
        good, msg = sync_one(code, topic, m, force=force, verbose=verbose)
        if good:
            ok += 1
        else:
            bad.append((code, topic, msg))
    if verbose:
        print("  → 同步 %d / %d" % (ok, len(pairs)))
        for b in bad:
            print("  ❌ %s__%s: %s" % b)
    return ok, len(pairs), bad


if __name__ == "__main__":
    force = "--force" in sys.argv
    print("=== FARS → 飞书云文档同步 ===")
    o, t, b = sync_all(force=force)
    sys.exit(0 if o == t else 1)
