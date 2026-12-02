#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前后端 insertCut 一致性回归。

前端 index.html 的 insertCut() 与后端 server.py 的 _insert_cut()
必须对同一段文本、同一词序算出**同一个字符偏移**。
否则 DOM 里显示的插入位置和后端实际落盘位置会错位
（症状：生成完文字跳位 / 和原文接不上）。

前端侧用 tools/parity_cut.js —— 它直接从 index.html **抽取**函数来算，
**不往生产代码里塞测试钩子**（钩子一旦漏删就是线上事故）。

跑法：
    /usr/bin/python3 tools/parity_cut.py
退出码：0 = 全部一致；1 = 有不一致或环境缺失。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

TEXTS = [
    "本文以《ESG and Firm Value: Evide》为题，研究 企业 ESG 表现与公司价值。研究重点在于ESG信息如何被资产价格吸收。",
    "第一句。第二句！第三句？第四句；第五句……",
    "这是纯中文的一段话没有任何标点符号在里面所以要靠中文串的边界来切",
    "Mixed English text without any CJK punctuation at all here",
    "半角,冒号:和,逗号.以及英文句号.都在这里",
    "括号(测试)和方括号[测试]还有书名号《测试》都要处理",
    "开头就是标点，然后是内容，再来一个标点！最后结束。",
    "承接词测试：这一刀会劈开。为题，研究继续。",
    "短",
    "a",
]


def backend_rows():
    sys.path.insert(0, ROOT)
    os.environ.setdefault("FARS_NO_SERVE", "1")
    import server as srv
    rows = []
    for text in TEXTS:
        toks = srv._word_tokens(text)
        for w in range(len(toks) + 1):
            rows.append([text, w, srv._insert_cut(text, w, toks)])
    return rows


def frontend_rows():
    payload = os.path.join("/tmp", "fars_parity_payload.json")
    with open(payload, "w", encoding="utf-8") as f:
        json.dump({"texts": TEXTS}, f, ensure_ascii=False)
    out = subprocess.run(
        ["node", os.path.join(HERE, "parity_cut.js"), payload],
        capture_output=True, text=True, cwd=ROOT,
    )
    if out.returncode != 0:
        raise RuntimeError("node 侧失败：%s" % (out.stderr or out.stdout)[:400])
    return json.loads(out.stdout)["rows"]


def main():
    try:
        fe = frontend_rows()
    except Exception as e:
        print("  ❌ 前端取数失败：%s" % e)
        return 1
    be = backend_rows()

    print("前端样本 %d   后端样本 %d" % (len(fe), len(be)))
    if not fe or not be:
        print("  ❌ 样本为空 —— 这不算通过")
        return 1

    femap = {(r[0], r[1]): r[2] for r in fe}
    bemap = {(r[0], r[1]): r[2] for r in be}
    keys = [k for k in bemap if k in femap]
    if not keys:
        print("  ❌ 前后端样本键完全对不上 —— 这不算通过")
        return 1

    bad = [(k[0], k[1], femap[k], bemap[k]) for k in keys if femap[k] != bemap[k]]
    print("可比样本 %d   不一致 %d" % (len(keys), len(bad)))
    if bad:
        for text, w, f, b in bad[:15]:
            print("  ✗ %r w=%s 前端=%s 后端=%s" % (text[:26], w, f, b))
        return 1
    print("  ✅ 前后端切点完全一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
