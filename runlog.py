#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""runlog.py — 构建运行轨迹：解析步骤 + 持久化 + 查询

背景（为什么需要这个）
----------------------
FARS IDE 的构建日志原来只存在内存里的 BUILD_STATE["log"]：
  · 进程一重启就全丢，没法回答「昨天那批跑得怎么样」
  · 是一坨纯文本，前端只能整段贴进 <pre>，看不出步骤边界
  · 没法回放，也没法对比两次运行

ClawsGO 那类产品把「每个动作落在哪一步、整段运行可回放」当核心卖点。
FARS IDE 的构建本来就是多步骤（[1/6]..[6/6]），信息全在日志里，
只是没被结构化。这里把它解析成步骤 + 落盘，让看板能显示时间线、
能查历史、能对比。

日志格式（来自 run_build.sh + build_paper.py）：
  === FARS build start 2026-11-21 18:17:29 ===
  code=FE111212 topic=ESG proj=/path
  [steer] steering 覆盖: horizon, xs, wlen, split_q | 备注: ...
  [1/6] 加载数据 ...
  [2/6] 加载 ESG 评分 ...
    0%|▏         | 0/64 [00:00<?, ?it/s]     ← tqdm 噪声，丢掉
  [3/6] 跑回归 ...
  ...
  [6/6] 生成论文 docx ...

  完成:
    - 行情宽表: 价格 (311, 5920) / 收益 (311, 5920)
    - 基准回归: N=194877, R2=0.0073
  === exit code: 0 ===

本模块只做三件事：解析、落盘、查询。不碰构建逻辑。
"""

import json
import os
import re
import time

# ── 步骤行：[1/6] 加载数据 ... ──────────────────────────────────────
_STEP_RE = re.compile(r"^\[(\d+)\s*/\s*(\d+)\]\s*(.+?)\s*$")
# ── 结果行（"完成:" 之后的 "  - xxx"）───────────────────────────────
_RESULT_RE = re.compile(r"^\s+-\s+(.+?)\s*$")
# ── 起始/结束标记 ───────────────────────────────────────────────────
_START_RE = re.compile(r"^===\s*FARS build start\s+(.+?)\s*===\s*$")
_EXIT_RE = re.compile(r"^===\s*exit code:\s*(-?\d+)\s*===\s*$")
# ── tqdm 进度条噪声（\r 分隔的一行里含百分比）──────────────────────
_TQDM_RE = re.compile(r"\d+%\s*\|")

# 已知噪声行前缀
_NOISE_PREFIX = ("Traceback (most recent call last)", "  File \"", "    ",
                 "PermissionError", "During handling of the above")


def _is_noise(line):
    """判断是否 tqdm / 栈帧噪声。"""
    if _TQDM_RE.search(line):
        return True
    s = line.strip()
    if not s:
        return True
    return False


def parse_log(lines):
    """把构建日志解析成结构化轨迹。

    返回：
      {
        "startedAt": "2026-11-21 18:17:29" | None,
        "endedAt":   同上 | None,
        "code": "FE111212" | None,
        "topic": "ESG" | None,
        "proj": "/path" | None,
        "steer": "..." | None,
        "steps": [{"n":1,"total":6,"label":"加载数据","status":"done|failed|pending"}],
        "results": ["行情宽表: ...", ...],
        "exitCode": 0 | None,
        "ok": True | False | None,
        "error": "异常摘要" | None,
        "warnings": ["[warn] ...", ...],
        "rawLines": int,
      }
    """
    out = {
        "startedAt": None, "endedAt": None,
        "code": None, "topic": None, "proj": None, "steer": None,
        "steps": [], "results": [], "exitCode": None, "ok": None,
        "error": None, "warnings": [], "rawLines": 0,
    }
    if not lines:
        return out

    in_results = False
    seen_steps = {}

    for raw in lines:
        line = (raw or "").rstrip("\n")
        out["rawLines"] += 1
        s = line.strip()

        if not s:
            continue

        m = _START_RE.match(s)
        if m:
            out["startedAt"] = m.group(1)
            continue

        m = _EXIT_RE.match(s)
        if m:
            out["exitCode"] = int(m.group(1))
            out["endedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
            continue

        if s.startswith("code="):
            parts = s.split()
            for p in parts:
                if p.startswith("code="):
                    out["code"] = p[5:]
                elif p.startswith("topic="):
                    out["topic"] = p[6:]
                elif p.startswith("proj="):
                    out["proj"] = p[5:]
            continue

        if s.startswith("[steer]"):
            out["steer"] = s[len("[steer]"):].strip()
            continue

        if s == "完成:":
            in_results = True
            continue

        if s.startswith("[warn]"):
            out["warnings"].append(s[len("[warn]"):].strip())
            continue

        # 栈帧 / 异常
        if s.startswith("Traceback (most recent call last)"):
            out["error"] = "构建抛出异常"
            continue
        if re.match(r"^[A-Za-z_][A-Za-z0-9_.]*(Error|Exception):", s):
            out["error"] = s[:200]
            continue
        if s.startswith("  File \"") and out["error"]:
            continue

        m = _STEP_RE.match(s)
        if m:
            in_results = False
            n, total, label = int(m.group(1)), int(m.group(2)), m.group(3)
            seen_steps[n] = {"n": n, "total": total, "label": label,
                             "status": "done", "detail": None}
            continue

        if in_results:
            m2 = _RESULT_RE.match(line)
            if m2:
                out["results"].append(m2.group(1))
                continue

    # 步骤按 n 排序；没跑到的（因为中途失败）标 pending
    ordered = [seen_steps[k] for k in sorted(seen_steps)]
    if ordered:
        total = ordered[0]["total"]
        for st in ordered:
            st["total"] = total
        last_n = ordered[-1]["n"]
        # 最后一步之后如果没跑完，标记为 failed
        if out["exitCode"] not in (0, None) and last_n == total:
            ordered[-1]["status"] = "failed"
        # 中间缺号 → 补 pending
        filled = []
        for st in ordered:
            while filled and filled[-1]["n"] + 1 < st["n"]:
                filled.append({"n": filled[-1]["n"] + 1, "total": total,
                               "label": "（未执行）", "status": "pending", "detail": None})
            filled.append(st)
        while len(filled) < total:
            filled.append({"n": filled[-1]["n"] + 1, "total": total,
                           "label": "（未执行）", "status": "pending", "detail": None})
        ordered = filled
    out["steps"] = ordered

    if out["exitCode"] is not None:
        out["ok"] = (out["exitCode"] == 0)
    return out


# ── 持久化 ──────────────────────────────────────────────────────────
def runs_dir(root):
    """运行历史目录（跟状态根走，隔离测试时自动隔离）。"""
    d = os.path.join(root, "runs")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def _safe_name(code, topic):
    s = "%s__%s" % (code, topic)
    return "".join(c if (c.isalnum() or c in "-_.") else "_" for c in s)


def save_run(root, code, topic, parsed, extra=None):
    """把一次运行落盘。返回落盘路径（失败返回 None）。"""
    d = runs_dir(root)
    if not d or not os.path.isdir(d):
        return None
    fn = _safe_name(code, topic) + ".json"
    fp = os.path.join(d, fn)
    rec = dict(parsed or {})
    rec["code"] = code
    rec["topic"] = topic
    rec["savedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
    if extra:
        rec.update(extra)
    try:
        tmp = fp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        os.replace(tmp, fp)
        return fp
    except Exception:
        return None


def list_runs(root, limit=50):
    """列出历史运行（新的在前）。"""
    d = runs_dir(root)
    if not d or not os.path.isdir(d):
        return []
    out = []
    try:
        for fn in os.listdir(d):
            if not fn.endswith(".json"):
                continue
            fp = os.path.join(d, fn)
            try:
                if os.path.getsize(fp) > 4 * 1024 * 1024:
                    continue
                with open(fp, "r", encoding="utf-8") as f:
                    r = json.load(f)
            except Exception:
                continue
            out.append({
                "code": r.get("code"), "topic": r.get("topic"),
                "ok": r.get("ok"), "exitCode": r.get("exitCode"),
                "startedAt": r.get("startedAt"), "endedAt": r.get("endedAt"),
                "savedAt": r.get("savedAt"),
                "stepCount": len(r.get("steps") or []),
                "resultCount": len(r.get("results") or []),
                "error": r.get("error"),
            })
    except Exception:
        pass
    out.sort(key=lambda x: (x.get("savedAt") or ""), reverse=True)
    return out[:limit]


def load_run(root, code, topic):
    """读一次历史运行。找不到返回 None。"""
    d = runs_dir(root)
    if not d or not os.path.isdir(d):
        return None
    fp = os.path.join(d, _safe_name(code, topic) + ".json")
    if not os.path.isfile(fp):
        return None
    try:
        with open(fp, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


if __name__ == "__main__":
    # 自测：直接喂真实日志
    import sys
    if len(sys.argv) > 1:
        with open(sys.argv[1], encoding="utf-8", errors="replace") as f:
            r = parse_log(f.read().splitlines())
    else:
        r = parse_log([
            "=== FARS build start 2026-11-21 18:17:29 ===",
            "code=FE111212 topic=ESG proj=/tmp/x",
            "[steer] steering 覆盖: horizon | 备注: t",
            "[1/6] 加载数据 ...",
            "[2/6] 加载 ESG 评分 ...",
            "  0%|          | 0/64 [00:00<?, ?it/s]",
            "[3/6] 跑回归 ...",
            "完成:",
            "  - 基准回归: N=194877, R2=0.0073",
            "=== exit code: 0 ===",
        ])
    print(json.dumps(r, ensure_ascii=False, indent=1))
