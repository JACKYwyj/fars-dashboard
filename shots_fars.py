"""采集 FARS 真实界面截图，供产品大纲 docx 使用。

⚠️ 每个 shot() 前后都做**状态变化**验证，避免截出重复帧。
"""
import os, json, hashlib
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8790"
OUT = "/tmp/fars_shots"
os.makedirs(OUT, exist_ok=True)
for f in os.listdir(OUT):
    os.remove(os.path.join(OUT, f))

SHOTS = []
HASHES = {}


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def shot(pg, name, note):
    path = os.path.join(OUT, "%02d_%s.png" % (len(SHOTS) + 1, name))
    pg.screenshot(path=path, full_page=False)
    h = md5(path)
    if h in HASHES:
        os.remove(path)
        print("  ⚠️ 跳过重复帧 %s（与 %s 相同）" % (name, HASHES[h]))
        return None
    HASHES[h] = name
    SHOTS.append({"file": os.path.basename(path), "note": note})
    print("  📸 %s — %s" % (os.path.basename(path), note))
    return path


def wait_mod_suggestions(pg, timeout=90):
    for _ in range(timeout):
        st = pg.evaluate("""() => {
          const g = document.getElementById('fan-hud');
          const l = document.getElementById('fanList');
          const t = l ? (l.textContent || '') : '';
          return {open: !!(g && g.children.length > 0),
                  rows: document.querySelectorAll('#fanList .fl-row').length,
                  loading: /\\u6b63\\u5728\\u6839\\u636e\\u4e0a\\u4e0b\\u6587\\u751f\\u6210/.test(t)};
        }""")
        if st.get("rows", 0) > 1 and not st.get("loading"):
            return True
        pg.wait_for_timeout(1000)
    return False


# ⚠️ 选词必须在**同一个文本节点内**完成：
#   正文里 <b>/<i> 等行内标签把一句话切成多个 DOM 文本节点
#   （例如 intro 首句在 node[0]，后续 "Fama" 单独成 node[1]）
#   → 跨节点取 range 会被截断成第一个字符。
#   → 这里遍历所有文本节点，挑一个**长度够**的节点，取它的**前 N 字**。
SELECT_JS = """(args) => {
    const [part, minLen] = args;
    const el = document.querySelector('.ppart-text[data-body=' + part + ']');
    if (!el) return {err:'no el ' + part};
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let node, off = -1, best = null;
    while ((node = w.nextNode())){
        const v = node.nodeValue;
        if (v.length >= minLen){ best = node; break; }
    }
    if (!best) return {err:'no node long enough'};
    const rng = document.createRange();
    rng.setStart(best, 0);
    rng.setEnd(best, minLen);
    const s = window.getSelection();
    s.removeAllRanges(); s.addRange(rng);
    el.dispatchEvent(new MouseEvent('mouseup', {bubbles:true, button:0}));
    return {ok:true, snippet: s.toString()};
}"""

with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page(viewport={"width": 1680, "height": 1050}, device_scale_factor=2)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(BASE + "/", wait_until="domcontentloaded")
    pg.wait_for_timeout(4000)

    # ① 工作台空态
    shot(pg, "workbench_empty", "工作台首屏：顶栏状态 + 左侧论文列表 + 中央正文区 + 右侧控制面板")

    # ② 打开真实论文
    pg.locator('#taskList button[data-code="FE111234"]').first.click()
    pg.wait_for_timeout(4000)
    shot(pg, "workbench_paper", "论文工作台：左侧任务列表（含状态与进度）、中央正文八段结构、右侧悬浮控制面板")

    # ③ 正文区（滚到有内容处）
    pg.evaluate("() => { const e=document.querySelector('.ppart-text[data-body=\"results\"]'); if(e) e.scrollIntoView({block:'center'}); }")
    pg.wait_for_timeout(1200)
    shot(pg, "manuscript", "正文编辑区：摘要/引言/文献/数据/方法/结果/稳健性/结论 分段撰写，每段带状态、审计徽章与「编辑/生成/重置/钉住」")

    # ④ 右栏工作流面板
    pg.evaluate("() => { const s=document.getElementById('workflowSec'); if(s) s.scrollIntoView({block:'center'}); }")
    pg.wait_for_timeout(900)
    shot(pg, "workflow", "可重现工作流：① 备齐真实产物 → ② 派生大纲 → ③ 逐节写作 → ④ 完整性审计，四步闭环")

    # ⑤ 规格编辑器（旋钮）
    pg.evaluate("() => { const s=document.getElementById('editorSec'); if(s) s.scrollIntoView({block:'center'}); }")
    pg.wait_for_timeout(900)
    shot(pg, "spec_editor", "规格编辑器：方向强度 / 语气 / 笔法等旋钮，改动即时作用于预览")

    # ⑥ 左侧任务列表右键菜单
    pg.locator('#taskList button[data-code="FE111234"]').first.click(button="right")
    pg.wait_for_timeout(900)
    shot(pg, "task_context_menu", "左侧任务列表右键菜单：重命名 / 导出 PDF / 导出 Word / 删除等论文级操作")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(500)

    # ⑦ 设置面板
    pg.locator('#btnSettings').click()
    pg.wait_for_timeout(1500)
    shot(pg, "settings", "设置面板：模型选择、API 接入、端口、生成参数与诊断导出")
    pg.locator('#btnSettingsClose').click()
    pg.wait_for_timeout(800)

    # ⑧ FAN HUD 写作方向
    pg.locator('#btnFanHud').click()
    pg.wait_for_timeout(3000)
    shot(pg, "fanhud_direction", "FAN HUD 写作方向扇面：指针移动实时预览方向候选（含依据），点击即确认写入论文方向")

    # ⑨ 选区改写 —— 本次新功能
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(800)
    pg.evaluate("() => { const e=document.querySelector('.ppart-text[data-body=\"intro\"]'); if(e) e.scrollIntoView({block:'center'}); }")
    pg.wait_for_timeout(1000)
    r = pg.evaluate(SELECT_JS, ['intro', 60])
    print("  选词结果:", r)
    pg.wait_for_timeout(1500)
    ok = wait_mod_suggestions(pg, 100)
    print("  建议加载:", ok)
    if ok:
        st = pg.evaluate("() => { const l=document.getElementById('fanList'); return {rows: document.querySelectorAll('#fanList .fl-row').length, txt: l?(l.textContent||'').slice(0,300):''}; }")
        print("  列表:", st)
        shot(pg, "selection_modify", "选区改写（本次新增）：左键选中正文任一段文字 → 自动弹出 FAN HUD → 依据上下文给出带「依据」的修改建议 → 确认后即时改写并落盘")

    # ⑩ 文献/数据查看器
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(700)
    pg.evaluate("() => { const s=document.querySelector('#srcTabs'); if(s) s.scrollIntoView({block:'center'}); }")
    pg.wait_for_timeout(900)
    shot(pg, "sources", "文献与数据查看器：文献 PDF / 数据集 / 已下载 三个页签，点条目打开 PDF 或 CSV 表格")

    # ⑪ 知乎热榜面板（路演新增）
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(600)
    got = False
    for _ in range(40):
        n = pg.evaluate("() => document.querySelectorAll('#zhList .zh-item').length")
        if n: got = True; break
        pg.wait_for_timeout(1000)
    print("  知乎热榜条目:", n if got else 0)
    if got:
        pg.evaluate("() => { const s=document.getElementById('zhihuSec'); if(s) s.scrollIntoView({block:'center'}); }")
        pg.wait_for_timeout(1000)
        shot(pg, "zhihu_hot", "知乎热榜选题（右栏新增）：抓取知乎实时热榜，点任一问题即可建立论文骨架，选题来源自动落盘")

    # ⑫ 刘看山陪伴体特写
    pg.evaluate("() => { const k=document.getElementById('ksn'); if(k){ k.setAttribute('data-state','wave'); document.getElementById('ksnImg').src='/assets/kanshan/wave.gif'; const b=document.getElementById('ksnBubble'); b.innerHTML='选中的这段，要怎么改？'; b.classList.add('on'); } }")
    pg.wait_for_timeout(1200)
    shot(pg, "kanshan", "刘看山陪伴体（知乎官方 IP 素材）：状态跟随真实工作状态切换 —— 待机 / 写作 / 拖拽 / 选词 / 互动")

    # ⑬ 选题 → 建论文对话框
    if got:
        pg.locator('#zhList .zh-item').first.click()
        pg.wait_for_timeout(1200)
        shot(pg, "zhihu_start", "从知乎选题开题：选定问题后选择研究主题，系统创建论文骨架并自动打开")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(500)

    print("\n=== JS 报错 ===", errs[:5] or "无")
    print("=== 有效截图 ===", len(SHOTS))
    json.dump(SHOTS, open("/tmp/fars_shots.json", "w"), ensure_ascii=False, indent=2)
    br.close()
