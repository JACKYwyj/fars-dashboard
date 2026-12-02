#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全量功能体检：逐个打所有 API，记录 ok/err/耗时。

用法: python3 qa_full.py [BASE_URL]
"""
import base64
import io
import json
import sys
import time
import urllib.error
import urllib.request
import zipfile

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8791").rstrip("/")

RESULTS = []
STATE = {}


def call(method, path, body=None, timeout=90, expect_json=True):
    url = BASE + path
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw_body = r.read()
            code = r.status
    except urllib.error.HTTPError as e:
        raw_body = e.read()
        code = e.code
    except Exception as e:
        return {"ok": False, "error": "EXC: %s" % e}, 0.0
    dt = time.time() - t0
    if not expect_json:
        return {"ok": code == 200, "_status": code, "_bytes": len(raw_body)}, dt
    try:
        d = json.loads(raw_body.decode("utf-8", "replace"))
    except Exception:
        return {"ok": False, "error": "非JSON(%d字节): %s" % (len(raw_body), raw_body[:80]), "_status": code}, dt
    if not isinstance(d, dict):
        d = {"ok": None, "_list": d}
    d.setdefault("ok", None)
    d["_status"] = code
    return d, dt


def check(name, method, path, body=None, expect_ok=True, timeout=90,
          expect_json=True, note="", graceful=False):
    """expect_ok=True  → 必须返回 ok=True
       expect_ok=False → 必须**优雅失败**（有明确 error 字符串，不是 500/崩溃）
       graceful=True   → 只要 HTTP 2xx 且没抛异常就算过（用于没有 ok 字段的正常接口）
    """
    d, dt = call(method, path, body, timeout, expect_json)
    if graceful:
        good = (d.get("_status") or 200) < 400 and not d.get("error")
        err = "" if good else str(d.get("error") or d.get("_status"))[:140]
    elif expect_ok:
        good = (d.get("ok") is True)
        err = "" if good else str(d.get("error") or d.get("_status") or "ok=%s" % d.get("ok"))[:140]
    else:
        # 期望失败：应用约定是 **200 + {ok:false, error:"..."}**（少数接口用 4xx）。
        # 判定标准：有明确 error 字符串、不是 500、不是异常堆栈。
        st = d.get("_status") or 0
        e = d.get("error")
        has_err = bool(e) and not str(e).startswith(("Traceback", "EXC:"))
        good = (d.get("ok") is False) and has_err and st < 500
        err = "" if good else "非优雅失败 status=%s ok=%s error=%r" % (st, d.get("ok"), str(e)[:90])
    RESULTS.append((name, good, dt, err, note))
    print("  %s %-32s %6.2fs %s" % ("OK " if good else "FAIL", name, dt, err))
    return d


def section(t):
    print("\n=== %s ===" % t)


def make_docx(paras):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>")
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>")
        body = "".join(
            '<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % p.replace("&", "&amp;").replace("<", "&lt;")
            for p in paras)
        z.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body>%s</w:body></w:document>" % body)
    return buf.getvalue()


# ============================ 1. 基础 ============================
section("1. 基础健康 / 状态")
check("health", "GET", "/health", expect_json=False)
check("api/state", "GET", "/api/state", graceful=True)
check("api/paper_parts", "GET", "/api/paper_parts", graceful=True)
check("api/spec", "GET", "/api/spec?code=DEMO01&topic=Stock", graceful=True)

section("2. 设置")
check("settings/get", "GET", "/api/settings/get", graceful=True)
check("settings/preset", "POST", "/api/settings/preset", {"presetId": "default"}, expect_ok=False)
check("settings/save", "POST", "/api/settings/save", {"esg": 1, "horizon": 6})
check("settings/test", "POST", "/api/settings/test", {})
check("settings/reset", "POST", "/api/settings/reset", {})

section("3. 数据源面板")
check("sources/list", "GET", "/api/sources/list?code=DEMO01&topic=Stock")
check("sources/search", "GET", "/api/sources/search?q=returns&code=DEMO01&topic=Stock")
check("sources/data_search", "GET", "/api/sources/data_search?q=mom12&code=DEMO01&topic=Stock")
check("sources/view(无path→优雅失败)", "GET", "/api/sources/view?name=panel_meta.json", expect_ok=False)
check("sources/preview", "GET", "/api/sources/preview?name=panel_meta.json&code=DEMO01&topic=Stock")

section("4. 回归预览")
check("preview 基本", "GET", "/api/preview?code=DEMO01&topic=Stock&horizon=6&xs=mom12,vol36,turnover&wlen=180&split_q=&esg=1")
check("preview 含ESG", "GET", "/api/preview?code=DEMO01&topic=ESG&horizon=6&xs=mom12,vol36&wlen=180&split_q=&esg=1")
check("preview split_q", "GET", "/api/preview?code=DEMO01&topic=Stock&horizon=3&xs=mom12,rev1,vol36,turnover&wlen=None&split_q=0.670&esg=0")
check("preview 无效因子(优雅失败)", "GET", "/api/preview?code=DEMO01&topic=Stock&horizon=6&xs=NOT_A_FACTOR&wlen=180&split_q=&esg=0", expect_ok=False)

section("5. 文件导入导出")
docx = make_docx([
    "Stock Return Predictability",
    "Abstract",
    "We examine the cross-section of expected stock returns.",
    "1. Introduction",
    "Fama and French (1992) is the classic starting point. Carhart (1997) adds momentum.",
    "2. Data",
    "We use monthly data from 1963 to 2020.",
    "3. Method",
    "We regress excess returns on the three-factor model.",
    "4. Results",
    "The results are significant at the five percent level.",
    "5. Conclusion",
    "Returns are predictable.",
])
d = check("files/import docx", "POST", "/api/files/import",
          {"filename": "qa_test.docx", "dataBase64": base64.b64encode(docx).decode()})
CODE, TOPIC = "IMP001", "Stock"
if d.get("ok"):
    e = d.get("entry") or {}
    CODE, TOPIC = e.get("code") or CODE, e.get("topic") or TOPIC
    print("      → 导入编号 %s / 主题 %s" % (CODE, TOPIC))
STATE["code"], STATE["topic"] = CODE, TOPIC
P = "/api/paper/%s/%s" % (CODE, TOPIC)

check("files/export docx", "POST", "/api/files/export", {"code": CODE, "topic": TOPIC, "format": "docx"}, expect_json=False)
check("files/export md", "POST", "/api/files/export", {"code": CODE, "topic": TOPIC, "format": "md"}, expect_json=False)
check("files/export txt", "POST", "/api/files/export", {"code": CODE, "topic": TOPIC, "format": "txt"}, expect_json=False)
check("files/export json", "POST", "/api/files/export", {"code": CODE, "topic": TOPIC, "format": "json"}, expect_json=False)
check("files/rename", "POST", "/api/files/rename", {"code": CODE, "topic": TOPIC, "title": "QA改名论文"})
check("files/duplicate", "POST", "/api/files/duplicate", {"code": CODE, "topic": TOPIC})

section("6. 论文读取 / 保存")
d = check("paper/get", "GET", P, graceful=True)
check("paper/save 单节", "POST", P + "/save", {"partKey": "abstract", "text": "QA 测试摘要。"})
check("paper/save 多节", "POST", P + "/save", {"parts": {"abstract": "多节保存摘要。"}})
check("paper/save 嵌套dict(防污染)", "POST", P + "/save", {"parts": {"abstract": {"text": "嵌套格式摘要。"}}})
d = check("paper/get 验证无污染", "GET", P, graceful=True)
_abs = ((d.get("paper") or d).get("parts", {}).get("abstract", {}) or {}).get("text") or ""
if "{" in _abs and "text" in _abs:
    RESULTS.append(("save 未污染正文", False, 0, "正文被 dict 污染: %s" % _abs[:60], ""))
    print("  FAIL save 未污染正文             正文被污染: %s" % _abs[:60])
else:
    RESULTS.append(("save 未污染正文", True, 0, "", ""))
    print("  OK  save 未污染正文")
check("paper/workflow", "POST", P + "/workflow", {})
check("paper/cite_support", "POST", P + "/cite_support", {})
check("paper/audit", "POST", P + "/audit", {})
check("paper/pins toggle", "POST", P + "/pins", {"op": "toggle", "part": "method"})
check("paper/pins clear", "POST", P + "/pins", {"op": "clear"})
check("paper/refs add", "POST", P + "/refs", {"op": "add", "title": "QA 测试文献", "source": "手工", "year": 2024})
check("paper/refs remove", "POST", P + "/refs", {"op": "remove", "title": "QA 测试文献"})
check("paper/outline", "POST", P + "/outline", {})
check("paper/chart", "POST", P + "/chart", {"chartType": "bar", "title": "QA 图"})
check("paper/table", "POST", P + "/table", {"title": "QA 表"})
check("paper/requirement", "POST", P + "/requirement", {"text": "要求：多图表少文字，全部口述。"})

section("7. 写作 / 生成")
check("paper/direction", "POST", P + "/direction", {"direction": "实证"})
check("paper/direction_at", "POST", P + "/direction_at", {"text": "Fama and French (1992) 提出的三因子模型。", "atChar": 5})
check("paper/method_weights", "POST", P + "/method_weights", {"method": "ols"})
check("paper/reparagraph", "POST", P + "/reparagraph", {})
check("paper/lit_dedupe", "POST", P + "/lit_dedupe", {})

section("8. 文献")
check("refs_gaps", "POST", P + "/refs_gaps", {})
check("refs_autofill", "POST", P + "/refs_autofill", {"download": False, "enrich": 0}, timeout=240)

section("9. 诊断 / 引导")
check("diag/stats", "GET", "/api/diag/stats")
check("diag/logs", "GET", "/api/diag/logs", expect_json=False)
check("diag/client", "POST", "/api/diag/client", {})
check("focus", "POST", "/api/focus", {"text": "CAPM 资本资产定价模型"}, graceful=True)
check("steer", "POST", "/api/steer", {"code": CODE, "topic": TOPIC, "patch": {}})
check("steer/clear", "POST", "/api/steer/clear", {"code": CODE, "topic": TOPIC})
check("build", "POST", "/api/build", {"code": CODE, "topic": TOPIC}, timeout=120, expect_ok=False)

section("10. 边界 / 错误处理")
check("preview 不存在论文", "GET", "/api/preview?code=NOPE99&topic=Stock&horizon=6&xs=mom12&wlen=180&split_q=&esg=0", expect_ok=False)
check("paper/get 不存在", "GET", "/api/paper/NOPE99/Stock", expect_ok=False)
check("import 空内容", "POST", "/api/files/import", {"filename": "x.docx", "dataBase64": ""}, expect_ok=False)
check("import 非法base64", "POST", "/api/files/import", {"filename": "x.docx", "dataBase64": "!!!notb64!!!"}, expect_ok=False)
check("import 非docx", "POST", "/api/files/import", {"filename": "x.txt", "dataBase64": base64.b64encode(b"hello").decode()}, expect_ok=False)
check("save 未知 partKey", "POST", P + "/save", {"partKey": "__nope__", "text": "x"})
check("insert 未知 part", "POST", P + "/insert", {"partKey": "__nope__", "element": {"kind": "text"}}, expect_ok=False)
check("pins 未知 part", "POST", P + "/pins", {"op": "toggle", "part": "__nope__"}, expect_ok=False)
check("refs 缺 title", "POST", P + "/refs", {"op": "add"}, expect_ok=False)
check("focus 缺 text", "POST", "/api/focus", {}, expect_ok=False)

# ============================ 汇总 ============================
print("\n" + "=" * 74)
fails = [r for r in RESULTS if not r[1]]
print("总计 %d 项，通过 %d，失败 %d" % (len(RESULTS), len(RESULTS) - len(fails), len(fails)))
if fails:
    print("\n失败明细:")
    for n, g, dt, err, note in fails:
        print("  ❌ %-32s %6.2fs  %s" % (n, dt, err))
    sys.exit(1)
print("✅ 全部通过")
