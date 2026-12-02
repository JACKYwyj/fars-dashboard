#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Meta腾讯比较研究 · 飞书看板实时同步器。

问题（owner 2026-12-02）：「现在没有实时在飞书更新任务进度 有修改方法吗」
解法：本地进度状态 → 飞书看板文档，文件一变就推。

  1. 状态源：项目内 `05_写作素材/进度状态.json`（agent 干活时改它）
  2. 推送：
     - 顶部进度表  → 逐格比对，只改有变化的单元格（PATCH update_text_elements）
     - 底部「自动同步日志」段 → 追加事件（文件新增/状态变更），上限 30 条
  3. 触发：
     - launchd WatchPaths 监听项目目录（文件一动就跑）
     - 手动：python3 progress_sync.py

幂等：状态文件里存已写入的表格单元格内容与日志 block_id，重复跑不产生重复行。
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fsapi  # noqa: E402

# ---- 配置 ----
DOC_TOKEN = "ETnJdpU4foDoXLxLF61cX0KMnYb"
TABLE_BLOCK = "doxcnnndunIWm5a3NixZ82vbA3d"   # 顶部进度表
LOG_MARKER = "自动同步日志"
PROJECT = os.path.expanduser("~/Desktop/Meta腾讯比较研究")
# ⚠️ 状态源必须放 workspace：实测 launchd 进程读 ~/Desktop 会报
#    OSError [Errno 11] Resource deadlock avoided（TCC 拦截）。
#    Desktop 侧留软链，主人照常在项目里编辑同一个文件。
STATE_SRC = os.path.join(os.path.expanduser("~/.openclaw/workspace"), "state",
                        "meta_tencent_progress.json")
STATE_DIR = os.path.expanduser("~/.openclaw/workspace/state")
STATE_OUT = os.path.join(STATE_DIR, "progress_sync.json")
LOG_MAX = 30

# 进度表列序：阶段 | 状态 | 说明
STAGES = [
    "资料缺口审计", "补齐资料（数据）", "补齐资料（图表）", "撰写 5.4 公司价值",
    "第三章 3.3 股价走势", "第六章 讨论（Q2）", "第七章 结论（Q3 推荐）",
    "全文统稿 + 排版", "Word 排版与提交版",
]


def _log(msg):
    print("[progress_sync] %s" % msg, flush=True)


def load_state():
    try:
        with open(STATE_OUT, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"table": {}, "log_block_ids": [], "last_run": None, "last_status": {}}


def save_state(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_OUT)


def read_src():
    """读本地进度状态。缺失时用最小默认骨架。"""
    if not os.path.exists(STATE_SRC):
        return {"stages": {}, "note": ""}
    with open(STATE_SRC, encoding="utf-8") as f:
        return json.load(f)


def block_text(b):
    """取块的纯文本。"""
    for k in ("text", "heading1", "heading2", "heading3", "heading4", "bullet",
              "ordered", "quote", "code"):
        v = b.get(k)
        if isinstance(v, dict):
            els = v.get("elements") or []
            s = "".join((e.get("text_run") or {}).get("content", "") for e in els)
            if s:
                return s
    return ""


def all_blocks():
    return fsapi.doc_blocks(DOC_TOKEN)


def patch_text(block_id, content):
    fsapi.call("PATCH", "/docx/v1/documents/%s/blocks/%s" % (DOC_TOKEN, block_id),
               {"update_text_elements": {"elements": [{"text_run": {"content": content}}]}})


def root_children(blocks):
    return [b for b in blocks if b.get("parent_id") == DOC_TOKEN]


def build_rows(src):
    """由本地状态构造进度表 9 行（含表头）。"""
    st = src.get("stages") or {}
    rows = [["阶段", "状态", "说明"]]
    for name in STAGES:
        info = st.get(name) or {}
        rows.append([name, info.get("status", "⏳ 待写"), info.get("note", "")])
    # 表里原有第 9 行（附录 A–D）保留
    extra = st.get("_extra_row")
    if extra:
        rows.append(list(extra))
    return rows


def update_table(blocks, rows, state):
    """按行首文字定位单元格，只写有变化的。返回变更条数。"""
    table = next((b for b in blocks if b.get("block_id") == TABLE_BLOCK), None)
    if not table:
        _log("找不到进度表 block %s" % TABLE_BLOCK)
        return 0
    cells = [b for b in blocks if b.get("parent_id") == TABLE_BLOCK]
    # 单元格 → 其内部文本块
    cell_text_block = {}
    for c in cells:
        kids = [b for b in blocks if b.get("parent_id") == c.get("block_id")]
        if kids:
            cell_text_block[c["block_id"]] = kids[0]["block_id"]

    # 行顺序 = 每 3 个 cell 一行
    ncol = 3
    nrows = len(cells) // ncol
    changed = 0
    for r in range(nrows):
        row_cells = cells[r * ncol:(r + 1) * ncol]
        if r >= len(rows):
            break
        want = rows[r]
        for c_idx, cell in enumerate(row_cells):
            if c_idx >= len(want):
                continue
            tb = cell_text_block.get(cell["block_id"])
            if not tb:
                continue
            cur = block_text(next((b for b in blocks if b["block_id"] == tb), {}))
            new = want[c_idx]
            if cur != new:
                patch_text(tb, new)
                changed += 1
                state["table"][row_cells[0]["block_id"]] = new
    return changed


def find_log_section(blocks):
    """找「自动同步日志」标题块与其后的首个文本块。"""
    rc = root_children(blocks)
    for i, b in enumerate(rc):
        if LOG_MARKER in block_text(b):
            for nxt in rc[i + 1:]:
                if nxt.get("block_type") == 2:   # Text
                    return b["block_id"], nxt["block_id"]
            return b["block_id"], None
    return None, None


def append_log(blocks, line):
    """在文档末尾追加一条日志 bullet。返回新块 id（用于超限裁剪）。"""
    blk = {"block_type": 12, "bullet": {"elements": [{"text_run": {"content": line}}]}}
    rc = root_children(blocks)
    idx = len(rc)
    d = fsapi.call("POST", "/docx/v1/documents/%s/blocks/%s/children" % (DOC_TOKEN, DOC_TOKEN),
                   {"children": [blk], "index": idx})
    kids = d.get("children") or []
    return kids[0].get("block_id") if kids else None


def ensure_log_section(blocks):
    """确保文档末尾有「自动同步日志」标题 + 说明文本块。返回 (title_id, body_id)。"""
    title_id, body_id = find_log_section(blocks)
    if title_id:
        return title_id, body_id
    now = time.strftime("%Y-%m-%d %H:%M")
    fsapi.call("POST", "/docx/v1/documents/%s/blocks/%s/children" % (DOC_TOKEN, DOC_TOKEN),
               {"children": [
                   {"block_type": 4, "heading2": {"elements": [{"text_run": {"content": "自动同步日志"}}]}},
                   {"block_type": 2, "text": {"elements": [{"text_run": {
                       "content": "以下由本地同步器自动写入，每次项目文件变动即刷新。最后更新：%s" % now}}]}},
               ]})
    return None, None


def trim_log(blocks, state):
    """日志超过上限时删最旧的。"""
    ids = state.get("log_block_ids") or []
    while len(ids) > LOG_MAX:
        old = ids.pop(0)
        try:
            fsapi.call("DELETE", "/docx/v1/documents/%s/blocks/%s" % (DOC_TOKEN, old))
        except Exception as e:
            _log("删旧日志失败 %s: %s" % (old, e))
    state["log_block_ids"] = ids


def main():
    src = read_src()
    st = load_state()
    try:
        blocks = all_blocks()
    except Exception as e:
        _log("取块失败: %s" % e)
        return 1

    rows = build_rows(src)
    changed = update_table(blocks, rows, st)
    _log("进度表变更单元格 %d 个" % changed)

    # 追加一条状态日志（状态有变化或超过 5 分钟才写，避免刷屏）
    now = time.strftime("%Y-%m-%d %H:%M")
    st_now = {r[0]: (r[1], r[2]) for r in rows[1:] if r[0] in STAGES}
    last = st.get("last_status") or {}
    diff = [k for k in STAGES if last.get(k) != st_now.get(k)]
    last_ts = st.get("last_run_ts") or 0
    if diff or (time.time() - last_ts) > 300:
        ensure_log_section(blocks)
        blocks = all_blocks()
        line = "%s　%s" % (now, "；".join(
            "%s→%s" % (k, st_now.get(k, ("", ""))[0]) for k in diff) or "状态无变化，刷新")
        new_id = append_log(blocks, line)
        if new_id:
            st.setdefault("log_block_ids", []).append(new_id)
        st["last_run_ts"] = time.time()
        st["last_status"] = st_now
        _log("日志已追加: %s" % line)

    st["last_run"] = now
    trim_log(blocks, st)
    save_state(st)
    _log("完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
