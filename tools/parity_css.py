#!/usr/bin/env python3
"""指针层 CSS 语义比对：FARS vs 原版 Spaceship。

目的：把「十字准星 / I-beam / dot / marks / readout 这一层的 CSS」与原版
生产构建做**语义级** diff，而不是肉眼比对。

关键设计
--------
1. CSS 从**运行中的服务**抓（不是从仓库读）—— 抓到的就是用户看到的。
   原版：读 index.html 里的 <link rel=stylesheet> → 抓那个 CSS。
   FARS：读 index.html 里的 <style> 块。
2. 解析出 (selector, declarations)，展开 `:is(a,b)` 与 `:where(a,b)`，
   因为原版编译后（Lightning CSS）会把 `:is()` 拍平，FARS 是手写嵌套。
3. 解析 `var(--x)`：能解析到全局（:root）的替换成字面值；
   元素作用域的变量（如 `#cursor[data-live]{--line:...}`）保留原样，
   并单独抽出一张「自定义属性表」对比。
4. 只取**指针层作用域**的规则：selector 里出现 `#cursor` 或 `data-cursor`
   的规则。原版是单列纯阅读界面、FARS 是三栏仪表盘，全量 diff 全是噪音。

输出
----
  MISSING_IN_FARS  原版有、FARS 没有
  EXTRA_IN_FARS    FARS 有、原版没有
  VALUE_DIFF       同一 selector，声明值不同
  CUSTOM_PROPS     自定义属性（--line 之类）定义差异

用法
----
  python3 tools/parity_css.py                # 打印报告，exit 1 表示有差异
  python3 tools/parity_css.py --json out.json
  python3 tools/parity_css.py --baseline tools/parity_baseline.json
"""

import argparse
import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ORIGIN_URL = "http://127.0.0.1:5199/spaceship/"
FARS_INDEX = os.path.join(ROOT, "index.html")

# 指针层作用域：只关心这些
SCOPE_TOKEN = re.compile(r"#cursor|data-cursor")

# FARS 与原版的**同义元素不同命名**。比对前先归一，否则全是噪音。
#   .orb / .orbwrap  ←→  原版 #pointer（光球 / knob）
# FARS 叫 .orb，因为原版那个也叫 #pointer，容易和「指针层」混淆。
ALIASES = [
    (re.compile(r"\.orbwrap"), "#pointerwrap"),
    (re.compile(r"(?<![\w-])\.orb(?![\w-])"), "#pointer"),
]


def apply_aliases(sel):
    out = sel
    for pat, rep in ALIASES:
        out = pat.sub(rep, out)
    return out


# ---------------------------------------------------------------- 抓取

def fetch(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def grab_original_css(base=ORIGIN_URL):
    """抓原版**运行中服务**上的生产构建 CSS。

    注意：原版构建产物把规则**内联在 HTML 的 <style> 块**里，
    外链的 .css 只有 @font-face（字体 data URI）。
    两边都要抓，否则规则数为 0。
    """
    html = fetch(base)
    css = []
    for block in re.findall(r"<style[^>]*>(.*?)</style>", html, re.S):
        css.append((base + "#inline-style", block))
    hrefs = re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"', html)
    if not hrefs:
        hrefs = re.findall(r'<link[^>]+href="([^"]+\.css)"[^>]*>', html)
    for h in hrefs:
        url = urllib.parse.urljoin(base, h)
        css.append((url, fetch(url)))
    if not css:
        raise SystemExit("原版：既没有内联 style，也没有 stylesheet link")
    return css


def grab_fars_css(index_path=FARS_INDEX):
    html = open(index_path, encoding="utf-8").read()
    blocks = re.findall(r"<style[^>]*>(.*?)</style>", html, re.S)
    if not blocks:
        raise SystemExit("FARS：index.html 里没有 <style> 块")
    return [("file://" + index_path, "\n".join(blocks))]


import urllib.parse  # noqa: E402  (放在 fetch 之后便于阅读)


# ---------------------------------------------------------------- 解析

def strip_comments(css):
    css = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    return css


def parse_rules(css):
    """产出 [(selector_text, declarations_text, at_prefix)]。

    处理嵌套 @media / @supports：递归展开，at_prefix 记下上下文。
    """
    css = strip_comments(css)
    rules = []
    _parse_block(css, "", rules)
    return rules


def _parse_block(css, prefix, out):
    i = 0
    n = len(css)
    buf = ""
    while i < n:
        ch = css[i]
        if ch == "{":
            # buf 是选择器
            sel = buf.strip()
            # 找匹配的右括号
            depth = 1
            j = i + 1
            body_start = j
            while j < n and depth:
                if css[j] == "{":
                    depth += 1
                elif css[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            body = css[body_start:j]
            buf = ""
            if sel.startswith("@"):
                # @media / @supports / @layer：递归
                inner = body
                cond = sel
                _parse_block(inner, (prefix + " " + cond).strip(), out)
            else:
                out.append((sel, body, prefix))
            i = j + 1
            continue
        if ch == "}":
            # 孤立右括号，忽略
            i += 1
            continue
        buf += ch
        i += 1


def expand_is(selector):
    """展开 :is(a, b) / :where(a, b) → 多 selector。

    原版编译后 CSS 已被 Lightning CSS 拍平（FARS 是手写 :is），
    不展开就会误判成「FARS 多了规则」。
    """
    def find_group(s):
        for tag in (":is(", ":where("):
            start = 0
            while True:
                k = s.find(tag, start)
                if k < 0:
                    return None
                depth = 0
                for idx in range(k + len(tag) - 1, len(s)):
                    if s[idx] == "(":
                        depth += 1
                    elif s[idx] == ")":
                        depth -= 1
                        if depth == 0:
                            return k, idx, tag
                start = k + 1
        return None

    def split_top(s):
        out, depth, cur = [], 0, ""
        for c in s:
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            if c == "," and depth == 0:
                out.append(cur.strip())
                cur = ""
            else:
                cur += c
        if cur.strip():
            out.append(cur.strip())
        return out

    results = [selector]
    changed = True
    rounds = 0
    while changed and rounds < 12:
        changed = False
        rounds += 1
        new = []
        for sel in results:
            g = find_group(sel)
            if not g:
                new.append(sel)
                continue
            start, end, tag = g
            head = sel[:start]
            inner = sel[start + len(tag):end]
            tail = sel[end + 1:]
            changed = True
            for alt in split_top(inner):
                new.append((head + alt + tail).strip())
        results = new
    return results


def norm_selector(sel):
    """规范化：去空格差异、统一引号、拆逗号。

    原版编译后属性选择器不带引号（[data-steer=behind]），
    FARS 手写带引号（[data-steer="behind"]）—— 不统一会误报成「规则缺失」。
    """
    sel = re.sub(r"\[([a-zA-Z-]+)\s*=\s*[\"']([^\"']+)[\"']\]", r"[\1=\2]", sel)
    parts = [re.sub(r"\s+", " ", s.strip()) for s in sel.split(",")]
    parts = [p for p in parts if p]
    return parts


def parse_decls(body):
    """→ (普通声明 dict, 自定义属性 dict)。"""
    plain, custom = {}, {}
    body = strip_comments(body)
    for chunk in body.split(";"):
        chunk = chunk.strip()
        if not chunk or ":" not in chunk:
            continue
        prop, val = chunk.split(":", 1)
        prop = prop.strip()
        val = val.strip()
        if not prop:
            continue
        if prop.startswith("--"):
            custom[prop] = val
        else:
            plain[prop] = re.sub(r"\s+", " ", val)
    return plain, custom


# ---------------------------------------------------------------- var 解析

VAR_RE = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)\s*(?:,\s*([^()]*(?:\([^()]*\)[^()]*)*))?\)")


def collect_global_vars(rules):
    """全局自定义属性：:root / html / body 上的。"""
    g = {}
    for sel, body, prefix in rules:
        if prefix:
            continue
        sels = norm_selector(sel)
        if not any(s in (":root", "html", "body", "html:root") for s in sels):
            continue
        _, custom = parse_decls(body)
        for k, v in custom.items():
            g[k] = v
    return g


def resolve_vars(value, globals_, depth=0):
    """把 var(--x) 换成全局字面值；解析不到的保留原样。"""
    if depth > 8 or "var(" not in value:
        return value

    def repl(m):
        name = m.group(1)
        if name in globals_:
            return resolve_vars(globals_[name], globals_, depth + 1)
        return m.group(0)

    return VAR_RE.sub(repl, value)


def resolve_shorthand_colors(value):
    """把 #ffffff1a / #ff5a1f4d 这类 8 位 hex 规整成 rgba()，
    使 #ffffff1a 与 rgba(255,255,255,.10) 能判为等价。"""
    def hex8(m):
        h = m.group(1)
        r, g, b, a = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16)
        return "rgba(%d,%d,%d,%.3f)" % (r, g, b, a / 255)

    v = re.sub(r"#([0-9a-fA-F]{8})\b", hex8, value)
    # 4 位 hex：#fff6 = rgba(255,255,255,0.4)
    def hex4(m):
        h = m.group(1)
        r, g, b = (int(c * 2, 16) for c in h[:3])
        a = int(h[3] * 2, 16) / 255
        return "rgba(%d,%d,%d,%.3f)" % (r, g, b, a)

    v = re.sub(r"#([0-9a-fA-F]{4})\b", hex4, v)
    # rgb(255 90 31 / .3) → rgba(255,90,31,0.300)
    def rgb_space(m):
        body = m.group(1)
        if "/" in body:
            c, a = body.split("/", 1)
            nums = [x.strip() for x in c.replace(",", " ").split()]
            a = a.strip()
            try:
                av = float(a)
            except ValueError:
                return m.group(0)
            return "rgba(%s,%s,%s,%.3f)" % (nums[0], nums[1], nums[2], av)
        return m.group(0)

    v = re.sub(r"rgb\(([^)]*)\)", rgb_space, v)
    # rgba(r,g,b,a) 数值规整
    def rgba_num(m):
        nums = m.group(1).split(",")
        if len(nums) != 3:
            return m.group(0)
        try:
            r, g, b = (int(x.strip()) for x in nums)
            av = float(m.group(2).strip())
        except ValueError:
            return m.group(0)
        return "rgba(%d,%d,%d,%.3f)" % (r, g, b, av)

    v = re.sub(r"rgba\(\s*(\d+\s*,\s*\d+\s*,\s*\d+)\s*,\s*([0-9.]+)\s*\)", rgba_num, v)
    # #rgb / #rrggbb
    v = re.sub(r"#([0-9a-fA-F]{6})\b", lambda m: "#" + m.group(1).lower(), v)
    v = re.sub(r"#([0-9a-fA-F]{3})\b", lambda m: "#" + m.group(1).lower(), v)
    v = re.sub(r"\s+", " ", v).strip()
    # calc 内的数值写法：0.75px 与 .75px 等价
    v = re.sub(r"(?<=[\s(,])0\.(\d)", r".\1", v)
    # !important 前后的空格无意义
    v = re.sub(r"\s*!\s*important", "!important", v)
    return v


# ---------------------------------------------------------------- 语义相等

RGBA_RE = re.compile(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([0-9.]+)\)")
COLOR_TOKEN_RE = re.compile(
    r"rgba\(\d+,\s*\d+,\s*\d+,\s*[0-9.]+\)|#[0-9a-fA-F]{3,8}\b")


def extract_colors(value):
    """抽出复合值（如 linear-gradient）里的颜色 token 列表。"""
    if value is None:
        return None
    toks = COLOR_TOKEN_RE.findall(value)
    return toks or None


def as_color(value):
    """把值解析成 (r,g,b,a)；不是颜色则返回 None。"""
    if value is None:
        return None
    m = RGBA_RE.fullmatch(value.strip())
    if m:
        r, g, b, a = (int(m.group(1)), int(m.group(2)), int(m.group(3)), float(m.group(4)))
        return (r, g, b, round(a, 2))
    if re.fullmatch(r"#[0-9a-f]{6}", value):
        h = value[1:]
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
    if re.fullmatch(r"#[0-9a-f]{3}", value):
        h = value[1:]
        return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 1.0)
    return None


def values_equal(a, b):
    """语义相等：颜色按数值容差比，其余按归一后的字符串比。"""
    if a == b:
        return True
    if a is None or b is None:
        return False
    # 先判裸颜色：避免对单个颜色 token 递归调用自身（会无限递归）
    plain_a, plain_b = as_color(a), as_color(b)
    if plain_a and plain_b:
        # alpha 容差 0.01：26/255=0.10196 与 .10 是同一个颜色
        return (plain_a[0] == plain_b[0] and plain_a[1] == plain_b[1]
                and plain_a[2] == plain_b[2]
                and abs(plain_a[3] - plain_b[3]) <= 0.01)
    if (plain_a and not plain_b) or (plain_b and not plain_a):
        return False
    # 复合值（如 linear-gradient）：颜色 token 逐一按容差比，骨架按字符串比
    ca, cb = extract_colors(a), extract_colors(b)
    if ca is not None and cb is not None and len(ca) == len(cb):
        sk_a = COLOR_TOKEN_RE.sub("C", a)
        sk_b = COLOR_TOKEN_RE.sub("C", b)
        # 逗号后空格无意义
        sk_a = re.sub(r"\s*,\s*", ",", sk_a)
        sk_b = re.sub(r"\s*,\s*", ",", sk_b)
        if sk_a != sk_b:
            return False
        return all(values_equal(x, y) for x, y in zip(ca, cb))
    # 时间单位：0.12s 与 120ms 等价
    def as_time(v):
        m = re.fullmatch(r"([0-9.]+)(ms|s)", v.strip())
        if not m:
            return None
        val, unit = float(m.group(1)), m.group(2)
        return val * 1000 if unit == "s" else val

    ta, tb = as_time(a), as_time(b)
    if ta is not None and tb is not None:
        return abs(ta - tb) < 0.5
    return False


# ---------------------------------------------------------------- 主流程

def build_table(css_sources):
    """→ (rules_table, custom, globals)

    rules_table: {selector: {prop: resolved_value}}  仅指针层作用域
    custom:      {selector: {--var: value}}
    """
    all_rules = []
    for url, css in css_sources:
        for sel, body, prefix in parse_rules(css):
            for s in expand_is(sel):
                for one in norm_selector(s):
                    all_rules.append((apply_aliases(one), body, prefix, url))
    globals_ = collect_global_vars([(s, b, p) for s, b, p, _ in all_rules])

    # 先收集各选择器自己的自定义属性（元素作用域）
    own_custom = {}
    for sel, body, prefix, url in all_rules:
        plain, cprops = parse_decls(body)
        if cprops:
            own_custom.setdefault(sel, {}).update(cprops)

    table = {}
    custom = {}
    for sel, body, prefix, url in all_rules:
        plain, cprops = parse_decls(body)
        # 自定义属性只收：指针层作用域的，或 :root 里的（后面再按引用过滤）
        if cprops and (SCOPE_TOKEN.search(sel) or sel in (":root", "html", "body")):
            cprops = {k: resolve_shorthand_colors(resolve_vars(v, globals_))
                      for k, v in cprops.items()}
            custom.setdefault(sel, {}).update(cprops)
        if not plain:
            continue
        if not SCOPE_TOKEN.search(sel):
            continue
        # 元素作用域的 var()：#cursor 自己定义的 --line 要优先于 :root 的。
        # 否则 #cursor .vertical 里的 var(--line) 会被解析成 :root 的 --line:18px（行高）。
        scope = dict(globals_)
        scope.update(own_custom.get(sel, {}))
        # 祖先作用域：#cursor 上定义的自定义属性对其后代生效
        for anc in ("#cursor", "#cursor[data-live]", "#cursor[data-zone=text]"):
            if anc in own_custom:
                scope.update(own_custom[anc])
        d = table.setdefault(sel, {})
        for k, v in plain.items():
            rv = resolve_shorthand_colors(resolve_vars(v, scope))
            d[k] = rv
    return table, custom, globals_


def diff(orig, fars):
    only_orig = sorted(set(orig) - set(fars))
    only_fars = sorted(set(fars) - set(orig))
    value_diff = []
    for sel in sorted(set(orig) & set(fars)):
        o, f = orig[sel], fars[sel]
        for prop in sorted(set(o) | set(f)):
            ov, fv = o.get(prop), f.get(prop)
            if not values_equal(ov, fv):
                value_diff.append({"selector": sel, "prop": prop,
                                   "original": ov, "fars": fv})
    return only_orig, only_fars, value_diff


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--baseline", default=os.path.join(HERE, "parity_baseline.json"))
    args = ap.parse_args()

    orig_src = grab_original_css()
    fars_src = grab_fars_css()
    orig_table, orig_custom, orig_globals = build_table(orig_src)
    fars_table, fars_custom, fars_globals = build_table(fars_src)

    only_orig, only_fars, value_diff = diff(orig_table, fars_table)

    # 自定义属性差异（--line 等）
    cust_diff = []
    for sel in sorted(set(orig_custom) | set(fars_custom)):
        o = orig_custom.get(sel, {})
        f = fars_custom.get(sel, {})
        for prop in sorted(set(o) | set(f)):
            if not values_equal(o.get(prop), f.get(prop)):
                cust_diff.append({"selector": sel, "prop": prop,
                                  "original": o.get(prop), "fars": f.get(prop)})

    report = {
        "original_sources": [u for u, _ in orig_src],
        "fars_sources": [u for u, _ in fars_src],
        "scoped_rules": {"original": len(orig_table), "fars": len(fars_table)},
        "missing_in_fars": only_orig,
        "extra_in_fars": only_fars,
        "value_diff": value_diff,
        "custom_props_diff": cust_diff,
    }

    # 自定义属性差异要**限定在指针层实际引用到的令牌**内，
    # 否则 :root 下几十个 FARS 用不到的变量全是噪音。
    referenced = set()
    for table in (orig_table, fars_table):
        for props in table.values():
            for v in props.values():
                for m in VAR_RE.finditer(v):
                    referenced.add(m.group(1))
    cust_diff = [d for d in cust_diff
                 if d["prop"] in referenced
                 or SCOPE_TOKEN.search(d["selector"])]

    # 基线：已确认的「必要适配」，不计入差异
    accepted = []
    if os.path.exists(args.baseline):
        accepted = json.load(open(args.baseline)).get("accepted", [])

    def is_accepted(entry):
        """基线条目：

        {"kind":"value", "selector":..., "prop":..., "value":...}  声明值差异
        {"kind":"selector", "selector":...}                      整条规则差异
        """
        for a in accepted:
            kind = a.get("kind", "value")
            if kind == "selector":
                if a.get("selector") == entry.get("selector"):
                    return True
                continue
            if a.get("selector") and a["selector"] != entry.get("selector"):
                continue
            if a.get("prop") and a.get("prop") != entry.get("prop"):
                continue
            if "value" in a and a["value"] != entry.get("fars"):
                continue
            return True
        return False

    real_value_diff = [d for d in value_diff if not is_accepted(d)]
    real_cust_diff = [d for d in cust_diff if not is_accepted(d)]
    real_only_orig = [s for s in only_orig if not is_accepted({"selector": s})]
    real_only_fars = [s for s in only_fars if not is_accepted({"selector": s})]

    print("=" * 74)
    print("指针层 CSS 语义比对  FARS  vs  原版 Spaceship")
    print("=" * 74)
    print("原版 CSS : %s" % ", ".join(report["original_sources"]))
    print("FARS CSS : %s" % ", ".join(report["fars_sources"]))
    print("作用域内规则数：原版 %d / FARS %d\n" % (len(orig_table), len(fars_table)))

    if real_cust_diff:
        print("--- 自定义属性差异 ---")
        for d in real_cust_diff:
            print("  %s { %s }" % (d["selector"], d["prop"]))
            print("      原版: %s" % d["original"])
            print("      FARS: %s" % d["fars"])
        print()

    if value_diff:
        print("--- 声明值差异 ---")
        for d in value_diff:
            tag = "  (已接受适配)" if is_accepted(d) else ""
            print("  %s { %s }%s" % (d["selector"], d["prop"], tag))
            print("      原版: %s" % d["original"])
            print("      FARS: %s" % d["fars"])
        print()

    if real_only_orig:
        print("--- 原版有、FARS 缺 ---")
        for s in real_only_orig:
            print("  %s" % s)
        print()

    if real_only_fars:
        print("--- FARS 有、原版无 ---")
        for s in real_only_fars:
            print("  %s" % s)
        print()

    if not (real_value_diff or real_cust_diff or real_only_orig or real_only_fars):
        print("✓ 指针层 CSS 与原版一致（基线内的有意适配已剔除）")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print("\n报告已写入 %s" % args.json)

    hard = bool(real_value_diff or real_cust_diff or real_only_orig or real_only_fars)
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
