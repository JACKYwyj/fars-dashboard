#!/usr/bin/env python3
"""把 FARS 的行情/因子面板烘焙成 workspace 侧的缓存。

为什么要烘焙：
  launchd 守护进程没有 ~/Desktop 的 TCC 权限，读不了行情长表；
  但 homebrew python 在 launchd 下可以读（见 sync_state.py 实测）。
  所以用 homebrew python 跑本脚本，把大面板转成 .npz 放进 workspace，
  看板守护进程只读 workspace。

输出（脚本同级 state/ 下）：
  panel.npz       长表面板（列式存，见下）
  panel_meta.json 月份表 / 股票代码表 / 因子名
  px.npz          月末复权价宽表（算任意预测期的前瞻收益要用）
  px_meta.json    价格宽表的月份 / 股票代码
  esg.csv         ESG 横截面（若有）

用 .npz 而不是 parquet/pickle：
  - homebrew python 没装 pyarrow；
  - pickle 跨 pandas 大版本（3.0 写 / 2.3 读）有风险；
  - .npz 只是 numpy 数组，任何 python + numpy 都能读，零依赖。

存储格式说明（列式，避免 pandas 版本差异）：
  panel.npz 里的每个数组长度都是 N（观测数），按行对齐：
    month_index : int32[N]   → panel_meta.json 的 months[month_index]
    code_index  : int32[N]   → panel_meta.json 的 codes[code_index]
    <factor>    : float64[N]
"""

import json
import os
import sys

import numpy as np
import pandas as pd

BASE = os.path.expanduser("~/Desktop/FARS_Research")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state")
SRC = os.path.expanduser("~/Desktop/A股月度收益率_2001至今/月度收益率_长表.csv")

FACTORS = ["mom12", "rev1", "vol36", "turnover", "size_proxy"]


def stack_wide(df):
    """宽表 → Series。兼容 pandas 2 / 3 的 stack 签名差异。"""
    try:
        return df.stack(future_stack=True)
    except TypeError:
        return df.stack()


def as_long(wide, columns):
    """宽表 → (month_index, code_index, values) 三元组，全 numpy，无 pandas 拼接。

    wide 可能是 Series（只有月份轴，例如 mkt_vol）：
    这种要广播到所有股票 —— 它是市场层面的量，对每只股票取值相同。
    直接 to_frame().stack() 会造出一个叫 0 的假股票轴，编码表对不上。
    """
    if isinstance(wide, pd.Series):
        wide = pd.DataFrame(
            np.repeat(wide.to_numpy(dtype=np.float64)[:, None], len(columns), axis=1),
            index=wide.index, columns=columns)
    st = stack_wide(wide)
    # stack 后 index 是 (月份, 股票代码) 两层
    lvl0 = st.index.get_level_values(0)
    lvl1 = st.index.get_level_values(1)
    return lvl0, lvl1, st.to_numpy(dtype=np.float64)


def main():
    os.makedirs(OUT, exist_ok=True)

    if not os.path.isfile(SRC):
        print("行情数据缺失: %s" % SRC, file=sys.stderr)
        return 3

    d = pd.read_csv(SRC, dtype={"股票代码": str}, low_memory=False,
                    usecols=["年月", "股票代码", "数据状态", "月末复权价"])
    d = d[d["数据状态"] == "正常"].copy()
    d["年月"] = pd.to_datetime(d["年月"])
    px = d.pivot_table(index="年月", columns="股票代码", values="月末复权价")
    px.columns = [str(c) for c in px.columns]
    ret = px.pct_change(fill_method=None)

    # ---- 价格宽表（算任意预测期的前瞻收益要用）----
    px_months = [pd.Timestamp(m) for m in px.index]
    px_codes = [str(c) for c in px.columns]
    np.savez_compressed(os.path.join(OUT, "px.npz"),
                        values=px.to_numpy(dtype=np.float64),
                        month_index=np.arange(len(px_months), dtype=np.int32))
    with open(os.path.join(OUT, "px_meta.json"), "w", encoding="utf-8") as f:
        json.dump({"months": [m.strftime("%Y-%m-%d") for m in px_months],
                   "codes": px_codes}, f, ensure_ascii=False)

    # ---- 各因子 ----
    wides = {
        "mom12": px.pct_change(12, fill_method=None) - px.pct_change(1, fill_method=None),
        "rev1": -px.pct_change(1, fill_method=None),
        "vol36": ret.rolling(36, min_periods=24).std() * np.sqrt(12),
        "turnover": ret.abs().rolling(12, min_periods=6).mean(),
        "size_proxy": px.rolling(36, min_periods=24).mean(),
    }
    mkt = ret.mean(axis=1)
    wides["mkt_vol"] = mkt.rolling(12, min_periods=6).std() * np.sqrt(12)

    # 统一的月份 / 股票编码表：所有因子共用 px 的轴
    month_list = list(px_months)
    code_list = list(px_codes)
    m_idx = {m: i for i, m in enumerate(month_list)}
    c_idx = {c: i for i, c in enumerate(code_list)}

    # 收集所有 (月, 股) 键，按因子对齐到同一行序
    all_keys = []
    seen = set()
    per_factor = {}
    for name, wide in wides.items():
        lvl0, lvl1, vals = as_long(wide, px_codes)
        mi = np.array([m_idx[m] for m in lvl0], dtype=np.int32)
        ci = np.array([c_idx[str(c)] for c in lvl1], dtype=np.int32)
        per_factor[name] = (mi, ci, vals)
        for a, b in zip(mi.tolist(), ci.tolist()):
            k = (a, b)
            if k not in seen:
                seen.add(k)
                all_keys.append(k)

    # ---- 关键：复刻 build_paper 的 inner join 语义 ----
    # build_paper: 五个因子宽表各自 stack 成 (年月, 股票代码, 值)，
    # 然后依次 inner merge。inner merge 只对齐「键」，
    # 值可以是 NaN —— pandas 的 merge 不会因为值是 NaN 而丢行。
    # 所以「五者键的交集」= 五个因子宽表共有的 (月, 股) 组合，
    # 而不是「五者值都非空」的组合。这两者的差别很大：
    # 前者 = 1841120 行（生成器实测），后者只有 70 万行。
    #
    # 宽表 stack 出来的键集合 = 该宽表所有 (月, 股) 组合，
    # 与值是否为 NaN 无关。
    common = None
    for name in FACTORS:
        mi, ci, _vals = per_factor[name]
        keys = {(int(a), int(b)) for a, b in zip(mi, ci)}
        common = keys if common is None else (common & keys)
    common = common or set()

    key_index = {k: i for i, k in enumerate(sorted(common))}
    N = len(key_index)
    arr_mi = np.array([k[0] for k in key_index], dtype=np.int32)
    arr_ci = np.array([k[1] for k in key_index], dtype=np.int32)

    out = {"month_index": arr_mi, "code_index": arr_ci}
    for name, (mi, ci, vals) in per_factor.items():
        col = np.full(N, np.nan, dtype=np.float64)
        for j in range(len(mi)):
            k = (int(mi[j]), int(ci[j]))
            i = key_index.get(k)
            if i is not None:
                col[i] = vals[j]
        out[name] = col

    np.savez_compressed(os.path.join(OUT, "panel.npz"), **out)
    with open(os.path.join(OUT, "panel_meta.json"), "w", encoding="utf-8") as f:
        json.dump({
            "months": [m.strftime("%Y-%m-%d") for m in month_list],
            "codes": code_list,
            "nMonths": len(month_list),
            "nCodes": len(code_list),
            "factors": FACTORS,
            "rows": N,
        }, f, ensure_ascii=False)

    # ESG 横截面：找任意已生成项目里的缓存
    if os.path.isdir(BASE):
        for dname in sorted(os.listdir(BASE)):
            p = os.path.join(BASE, dname, "02_数据", "ESG评分_横截面.csv")
            if os.path.isfile(p):
                import shutil
                shutil.copy2(p, os.path.join(OUT, "esg.csv"))
                break

    print("panel %d 行 | %d 月 | %d 股 | px %s" % (N, len(month_list), len(code_list), px.shape))
    return 0


if __name__ == "__main__":
    sys.exit(main())
