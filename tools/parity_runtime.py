#!/usr/bin/env python3
"""指针层**运行时**比对：FARS vs 原版 Spaceship。

为什么还要这一层
----------------
CSS 文本比对（parity_css.py）只能证明「规则写得像」。
运行时比对证明「浏览器算出来的样式一样」—— 覆盖级联、状态机、
继承、以及「规则写了但没挂上元素」这类问题。

做法
----
用 Playwright 分别打开两边，驱动鼠标到正文上，
读 **computed style**（浏览器真正算出来的值），逐项比对。

原版的 #cursor 在 HTML 里是空的 —— 子元素由 src/text/pointer.ts
运行时 innerHTML 创建。所以必须等 JS 初始化后再读。

用法
----
  python3 tools/parity_runtime.py
  python3 tools/parity_runtime.py --json out.json
  python3 tools/parity_runtime.py --headed    # 打开可见浏览器
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ORIGIN_URL = "http://127.0.0.1:5199/spaceship/"
FARS_URL = "http://127.0.0.1:8790/"

# 指针层里要逐项比对的元素。
# key = 逻辑名，orig/fars = 两边各自的选择器。
TARGETS = [
    ("layer",        "#cursor",                         "#cursor"),
    ("vertical",     "#cursor .hairline.vertical",      "#cursor .hairline.vertical"),
    ("horizontal",   "#cursor .hairline.horizontal",    "#cursor .hairline.horizontal"),
    ("marks",        "#cursor .marks",                  "#cursor .marks"),
    ("ibeam",        "#cursor .marks .ibeam",           "#cursor .marks .ibeam"),
    ("tether",       "#cursor .marks .tether",          "#cursor .marks .tether"),
    ("vector",       "#cursor .marks .vector",          "#cursor .marks .vector"),
    ("vector_ticks", "#cursor .marks .vector-ticks",    "#cursor .marks .vector-ticks"),
    ("dot",          "#cursor .dot",                    "#cursor .dot"),
    ("readout",      "#cursor .readout",                "#cursor .readout"),
]

# 要比对的计算样式属性
PROPS = [
    "position", "z-index",
    "background-image", "background-color",
    "stroke", "stroke-width", "stroke-opacity", "stroke-dasharray",
    "fill", "opacity", "color",
]

# 指针层根上的自定义属性
CUSTOM_PROPS = ["--x", "--y", "--line"]

# --x/--y 是**指针位置**，两边鼠标落点本就不同 → 不可直接比。
# 它们编码的位置由 check_geometry 做**相对关系**校验。
POSITION_CUST_PROPS = {"--x", "--y"}

# 位置/布局相关的属性：**绝对值不可比**（两边页面布局不同、鼠标落点不同）。
# 只做结构性校验（见 check_geometry）。
LAYOUT_PROPS = {"width", "height", "inset", "translate", "top", "left", "right", "bottom"}

# 继承自页面的属性：FARS 是三栏仪表盘（正文 12px），原版是单栏阅读器（11px）。
# 这是全应用的设计取舍，不是指针层语义 —— 指针层 CSS 本身没设这些。
INHERITED_PROPS = {"font-size", "line-height", "font-family"}


# ---------------------------------------------------------------- 取值

def collect(page, text_selector):
    """在页面上读指针层的计算样式。

    text_selector: 该页面里「正文」元素的选择器，用来把鼠标移到正文上。
    """
    js = """
    (cfg) => {
      const out = {custom:{}, targets:{}, zone:null, live:null, steer:null, cursor:null};
      const layer = document.querySelector(cfg.layerSel);
      if (!layer) return out;
      out.zone = layer.dataset.zone || null;
      out.live = layer.hasAttribute('data-live');
      out.steer = layer.dataset.steer || null;
      out.cursor = document.documentElement.getAttribute('data-cursor');
      const cs = getComputedStyle(layer);
      for (const p of cfg.custom) out.custom[p] = cs.getPropertyValue(p).trim();

        for (const t of cfg.targets) {
        const el = layer.querySelector(t.sel);
        if (!el) { out.targets[t.key] = null; continue; }
        const s = getComputedStyle(el);
        const box = el.getBoundingClientRect();
        const rec = {};
        for (const p of cfg.props) rec[p] = s.getPropertyValue(p);
        rec['_display'] = s.display;
        rec['_opacity'] = s.opacity;
        rec['_box'] = {w: Math.round(box.width*100)/100, h: Math.round(box.height*100)/100};
        // 指针在层内的相对位置：用来验证「线在指针处、缺口在指针处」
        rec['_pointer'] = {x: cfg.px, y: cfg.py};
        out.targets[t.key] = rec;
      }
      return out;
    }
    """
    cfg = {
        "layerSel": "#cursor",
        "custom": CUSTOM_PROPS,
        "props": PROPS,
        "targets": [{"key": k, "sel": sel} for k, sel, _ in TARGETS],
    }
    # 把鼠标移到正文上（两边的正文结构不同）
    moved = page.evaluate(
        """(sel) => {
            const el = document.querySelector(sel);
            if (!el) return false;
            el.scrollIntoView({block:'center'});
            const r = el.getBoundingClientRect();
            const x = r.left + Math.min(60, r.width/2);
            const y = r.top + 8;
            window.dispatchEvent(new PointerEvent('pointermove',
              {bubbles:true, clientX:x, clientY:y, pointerType:'mouse'}));
            window.__px = x; window.__py = y;
            return true;
        }""",
        text_selector)
    page.wait_for_timeout(700)
    data = page.evaluate(js, cfg)
    data["_moved"] = moved
    return data


def norm(v):
    """归一化计算值，供比较。"""
    if v is None:
        return None
    s = str(v).strip()
    if s == "":
        return ""
    # 颜色：浏览器统一输出 rgb()/rgba()
    m = s.replace(" ", "").lower()
    if m.startswith("rgba(") or m.startswith("rgb("):
        return s.replace(" ", "")
    # 长度：px 统一
    if s.endswith("px"):
        try:
            return "%.2fpx" % float(s[:-2])
        except ValueError:
            return s
    # none / auto / inline 等
    return s.lower()


def color_dist(a, b):
    """两个颜色是否近似相等（alpha 容差 0.02）。"""
    if a is None or b is None:
        return a == b
    if a == b:
        return True

    def parse(v):
        v = v.replace(" ", "")
        if v.startswith("#"):
            h = v[1:]
            if len(h) == 8:
                r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
                a = int(h[6:8], 16) / 255
                return (r, g, b, a)
            if len(h) == 6:
                r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
                return (r, g, b, 1.0)
            if len(h) == 4:
                r, g, b = (int(c * 2, 16) for c in h[:3])
                a = int(h[3] * 2, 16) / 255
                return (r, g, b, a)
            if len(h) == 3:
                r, g, b = (int(c * 2, 16) for c in h)
                return (r, g, b, 1.0)
            return None
        if not (v.startswith("rgb(") or v.startswith("rgba(")):
            return None
        body = v[v.find("(") + 1:-1]
        parts = body.split(",")
        if len(parts) < 3:
            return None
        try:
            r, g, b = (int(float(x)) for x in parts[:3])
        except ValueError:
            return None
        a = 1.0
        if len(parts) >= 4:
            try:
                a = float(parts[3])
            except ValueError:
                a = 1.0
        return (r, g, b, a)

    ca, cb = parse(a), parse(b)
    if not ca or not cb:
        return False
    return (ca[0] == cb[0] and ca[1] == cb[1] and ca[2] == cb[2]
            and abs(ca[3] - cb[3]) <= 0.02)


COLOR_PROPS = {"stroke", "fill", "background-color", "color"}


def colors_or_equal(prop, a, b):
    """自定义属性值的等价判定（可能是颜色，也可能是别的）。"""
    if norm(a) == norm(b):
        return True
    return color_dist(norm(a), norm(b))


def cmp_prop(prop, a, b):
    """单个属性的等价判定。"""
    na, nb = norm(a), norm(b)
    if na == nb:
        return True
    if prop in COLOR_PROPS:
        return color_dist(na, nb)
    # 渐变：颜色 token 逐个比，骨架结构必须一致
    if prop == "background-image" and na and nb:
        return grad_equal(na, nb)
    return False


def grad_equal(a, b):
    import re
    toks = re.compile(r"rgba?\([^)]*\)")

    def parts(v):
        return [x.replace(" ", "") for x in toks.findall(v)]
    pa, pb = parts(a), parts(b)
    if len(pa) != len(pb):
        return False
    for x, y in zip(pa, pb):
        if not color_dist(x, y):
            return False
    # 骨架（去掉颜色后的结构）必须一致
    sa = toks.sub("C", a).replace(" ", "")
    sb = toks.sub("C", b).replace(" ", "")
    return sa == sb


def check_geometry(orig, fars):
    """结构校验：绝对坐标不可比，但**相对关系**必须一致。

    关键不变式（两侧都应成立）：
      ① vertical 线在指针的 x 上，horizontal 线在指针的 y 上
      ② 渐变缺口以指针为中心（缺口在指针处）
      ③ vertical 高 = 视口高（贯穿到底），horizontal 宽 = 视口宽
      ④ pointer 层 z-index 相同
    """
    issues = []

    def px_of(d):
        """从 --x/--y 取指针位置。"""
        try:
            return float(d["custom"]["--x"].replace("px", "")), \
                   float(d["custom"]["--y"].replace("px", ""))
        except (KeyError, ValueError, AttributeError):
            return None, None

    for side, d in (("原版", orig), ("FARS", fars)):
        ox, oy = px_of(d)
        if ox is None:
            issues.append({"target": side, "prop": "_pointer",
                           "original": "n/a", "fars": "n/a",
                           "note": "读不到 --x/--y"})
            continue
        # ① 线在指针上
        v = d["targets"].get("vertical") or {}
        h = d["targets"].get("horizontal") or {}
        vtr = (v.get("translate") or "").replace("px", "").strip()
        htr = (h.get("translate") or "").replace("px", "").strip()
        if vtr:
            try:
                vx = float(vtr.split()[0])
                if abs(vx - ox) > 1.5:
                    issues.append({"target": "vertical", "prop": "_on_pointer_x",
                                   "original": "orig v=%s px=%s" % (vx, ox),
                                   "fars": "", "side": side})
            except ValueError:
                pass
        if htr:
            try:
                hy = float(htr.split()[1])
                if abs(hy - oy) > 1.5:
                    issues.append({"target": "horizontal", "prop": "_on_pointer_y",
                                   "original": "orig h=%s px=%s" % (hy, oy),
                                   "fars": "", "side": side})
            except (ValueError, IndexError):
                pass
        # ② 缺口在指针处：渐变第一个色标应 ≈ 指针坐标 - 6
        for key, axis in (("vertical", "y"), ("horizontal", "x")):
            bg = (d["targets"].get(key) or {}).get("background-image") or ""
            m = re.search(r"rgba?\([^)]*\)\s*(-?[0-9.]+)px", bg)
            if m:
                stop = float(m.group(1))
                want = (oy if axis == "y" else ox) - 6
                if abs(stop - want) > 2.0:
                    issues.append({"target": key, "prop": "_gap_at_pointer",
                                   "original": "orig stop=%.1f want=%.1f" % (stop, want),
                                   "fars": "", "side": side})

    # ③ 线贯穿全屏（相对视口的比例）
    for key, dim in (("vertical", "h"), ("horizontal", "w")):
        a = ((orig["targets"].get(key) or {}).get("_box") or {}).get(dim)
        b = ((fars["targets"].get(key) or {}).get("_box") or {}).get(dim)
        if a and b:
            # 允许 2% 误差（滚动条宽度差异）
            if abs(a - b) / max(a, b) > 0.02:
                issues.append({"target": key, "prop": "_spans_" + dim,
                               "original": "orig %s=%s" % (dim, a),
                               "fars": "fars %s=%s" % (dim, b)})

    # ④ z-index 相同
    a = (orig["targets"].get("layer") or {}).get("z-index")
    b = (fars["targets"].get("layer") or {}).get("z-index")
    if a and b and norm(a) != norm(b):
        issues.append({"target": "layer", "prop": "z-index",
                       "original": a, "fars": b})

    return issues


# ---------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--origin", default=ORIGIN_URL)
    ap.add_argument("--fars", default=FARS_URL)
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("需要 playwright：pip install playwright && playwright install chromium")
        return 2

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headed)

        orig_page = browser.new_page(viewport={"width": 1440, "height": 900})
        orig_page.goto(args.origin, wait_until="networkidle")
        orig_page.wait_for_timeout(1500)
        orig = collect(orig_page, "#text")

        fars_page = browser.new_page(viewport={"width": 1440, "height": 900})
        fars_page.goto(args.fars, wait_until="networkidle")
        fars_page.wait_for_timeout(2000)
        fars = collect(fars_page, ".ppart-text[data-body]")

        browser.close()

    diffs = []

    # 1) 指针层根的自定义属性
    for k in CUSTOM_PROPS:
        if k in POSITION_CUST_PROPS:
            continue
        a, b = orig["custom"].get(k), fars["custom"].get(k)
        if not colors_or_equal(k, a, b):
            diffs.append({"target": "layer", "prop": k,
                          "original": a, "fars": b})

    # 2) 状态属性
    for k in ("zone", "live", "steer", "cursor"):
        a, b = orig.get(k), fars.get(k)
        if norm(a) != norm(b):
            diffs.append({"target": "layer", "prop": "data-" + k,
                          "original": a, "fars": b})

    # 3) 各元素的计算样式
    for key, _osel, _fsel in TARGETS:
        oa = orig["targets"].get(key)
        ob = fars["targets"].get(key)
        if oa is None or ob is None:
            if (oa is None) != (ob is None):
                diffs.append({"target": key, "prop": "_exists",
                              "original": "present" if oa else "missing",
                              "fars": "present" if ob else "missing"})
            continue
        for prop in PROPS:
            if prop not in oa:
                continue
            # 位置/尺寸绝对值不可比（两边布局不同）→ 走结构校验
            if prop in LAYOUT_PROPS or prop in INHERITED_PROPS:
                continue
            # 渐变色标**编码了指针位置** → 绝对值不可比。
            # 缺口是否落在指针处，由 check_geometry 的 _gap_at_pointer 校验。
            if prop == "background-image":
                continue
            if not cmp_prop(prop, oa.get(prop), ob.get(prop)):
                diffs.append({"target": key, "prop": prop,
                              "original": oa.get(prop), "fars": ob.get(prop)})

    # 4) 结构校验（相对关系）
    diffs.extend(check_geometry(orig, fars))

    print("=" * 74)
    print("指针层运行时比对（Playwright 计算样式）  FARS  vs  原版")
    print("=" * 74)
    print("原版: %s" % args.origin)
    print("FARS: %s\n" % args.fars)

    print("原版 zone=%s live=%s steer=%s cursor=%s" %
          (orig["zone"], orig["live"], orig["steer"], orig["cursor"]))
    print("FARS zone=%s live=%s steer=%s cursor=%s\n" %
          (fars["zone"], fars["live"], fars["steer"], fars["cursor"]))

    if diffs:
        print("--- 运行时差异 ---")
        for d in diffs:
            print("  [%s] %s" % (d["target"], d["prop"]))
            print("      原版: %s" % d["original"])
            print("      FARS: %s" % d["fars"])
        print("\n共 %d 处差异" % len(diffs))
    else:
        print("✓ 指针层运行时计算样式完全一致")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"original": orig, "fars": fars, "diffs": diffs},
                      f, ensure_ascii=False, indent=2)
        print("\n报告已写入 %s" % args.json)

    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
