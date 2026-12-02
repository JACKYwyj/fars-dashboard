#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 FARS 产品大纲 docx（含真实界面截图 + 操作指南）。

截图来源：tools/fars-dashboard/shots_fars.py 用 Playwright 在生产实例
（127.0.0.1:8790）上实拍，不是示意图。
"""
import os, json
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

SHOTS_DIR = "/tmp/fars_shots"
META = "/tmp/fars_shots.json"
OUT = os.path.join(os.path.expanduser("~/Desktop/FARS Dashboard 内测版"),
                "FARS 产品大纲.docx")

CJK = "PingFang SC"
LATIN = "Helvetica Neue"
MONO = "Menlo"

INK = RGBColor(0x1A, 0x1A, 0x1A)
INK2 = RGBColor(0x4A, 0x4A, 0x4A)
INK4 = RGBColor(0x8A, 0x8A, 0x8A)
HOT = RGBColor(0xE0, 0x4F, 0x1F)

CONTENT_W = 16.6  # cm


# ---------- 底层工具 ----------
def set_cjk(run, cjk=CJK, latin=LATIN):
    run.font.name = latin
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.append(rf)
    rf.set(qn("w:ascii"), latin)
    rf.set(qn("w:hAnsi"), latin)
    rf.set(qn("w:eastAsia"), cjk)


def style_doc(doc):
    st = doc.styles["Normal"]
    st.font.size = Pt(10.5)
    st.font.name = LATIN
    st.element.rPr.rFonts.set(qn("w:eastAsia"), CJK)
    pf = st.paragraph_format
    pf.space_after = Pt(6)
    pf.line_spacing = 1.45


def sec_setup(doc):
    for s in doc.sections:
        s.page_width = Cm(21)
        s.page_height = Cm(29.7)
        s.left_margin = Cm(2.2)
        s.right_margin = Cm(2.2)
        s.top_margin = Cm(2.0)
        s.bottom_margin = Cm(2.0)


def p(doc, text="", size=10.5, color=INK, bold=False, align=None,
      before=0, after=6, indent=0, mono=False, italic=False):
    par = doc.add_paragraph()
    if align:
        par.alignment = align
    par.paragraph_format.space_before = Pt(before)
    par.paragraph_format.space_after = Pt(after)
    if indent:
        par.paragraph_format.left_indent = Cm(indent)
    if text:
        r = par.add_run(text)
        r.font.size = Pt(size)
        r.font.color.rgb = color
        r.bold = bold
        r.italic = italic
        set_cjk(r, MONO if mono else CJK, MONO if mono else LATIN)
    return par


def rich(doc, parts, size=10.5, before=0, after=6, indent=0):
    """parts: [(text, {bold,color,mono,italic}), ...]"""
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(before)
    par.paragraph_format.space_after = Pt(after)
    if indent:
        par.paragraph_format.left_indent = Cm(indent)
    for text, opt in parts:
        r = par.add_run(text)
        r.font.size = Pt(opt.get("size", size))
        r.font.color.rgb = opt.get("color", INK)
        r.bold = opt.get("bold", False)
        r.italic = opt.get("italic", False)
        set_cjk(r, MONO if opt.get("mono") else CJK, MONO if opt.get("mono") else LATIN)
    return par


def h1(doc, num, text):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(20)
    par.paragraph_format.space_after = Pt(8)
    r = par.add_run("%s  %s" % (num, text))
    r.font.size = Pt(16)
    r.bold = True
    r.font.color.rgb = INK
    set_cjk(r)
    pbdr = OxmlElement("w:pBdr")
    bot = OxmlElement("w:bottom")
    bot.set(qn("w:val"), "single")
    bot.set(qn("w:sz"), "12")
    bot.set(qn("w:space"), "4")
    bot.set(qn("w:color"), "E04F1F")
    pbdr.append(bot)
    par._p.get_or_add_pPr().append(pbdr)
    return par


def h2(doc, text):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(13)
    par.paragraph_format.space_after = Pt(5)
    r = par.add_run(text)
    r.font.size = Pt(12.5)
    r.bold = True
    r.font.color.rgb = INK
    set_cjk(r)
    return par


def bullet(doc, text, level=0, bold_head=None):
    par = doc.add_paragraph()
    par.paragraph_format.left_indent = Cm(0.6 + level * 0.6)
    par.paragraph_format.space_after = Pt(3)
    par.paragraph_format.line_spacing = 1.4
    mark = "• " if level == 0 else "– "
    r = par.add_run(mark)
    r.font.size = Pt(10.5)
    r.font.color.rgb = HOT if level == 0 else INK4
    set_cjk(r)
    if bold_head:
        rb = par.add_run(bold_head)
        rb.font.size = Pt(10.5)
        rb.bold = True
        rb.font.color.rgb = INK
        set_cjk(rb)
    r2 = par.add_run(text)
    r2.font.size = Pt(10.5)
    r2.font.color.rgb = INK2
    set_cjk(r2)
    return par


def numbered(doc, n, title, detail):
    par = doc.add_paragraph()
    par.paragraph_format.left_indent = Cm(0.8)
    par.paragraph_format.space_after = Pt(2)
    r = par.add_run("%s " % n)
    r.font.size = Pt(10.5)
    r.bold = True
    r.font.color.rgb = HOT
    set_cjk(r)
    rt = par.add_run(title)
    rt.font.size = Pt(10.5)
    rt.bold = True
    rt.font.color.rgb = INK
    set_cjk(rt)
    if detail:
        par2 = doc.add_paragraph()
        par2.paragraph_format.left_indent = Cm(1.5)
        par2.paragraph_format.space_after = Pt(6)
        par2.paragraph_format.line_spacing = 1.4
        rd = par2.add_run(detail)
        rd.font.size = Pt(10)
        rd.font.color.rgb = INK2
        set_cjk(rd)


def shot(doc, fname, caption):
    path = os.path.join(SHOTS_DIR, fname)
    if not os.path.exists(path):
        return False
    par = doc.add_paragraph()
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    par.paragraph_format.space_before = Pt(6)
    par.paragraph_format.space_after = Pt(3)
    par.add_run().add_picture(path, width=Cm(CONTENT_W))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_after = Pt(12)
    r = cap.add_run(caption)
    r.font.size = Pt(8.5)
    r.font.color.rgb = INK4
    r.italic = True
    set_cjk(r)
    return True


def code_block(doc, lines):
    """等宽底色的操作步骤块"""
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
    cell = tbl.rows[0].cells[0]
    shade(cell, "F5F3EF")
    cell.paragraphs[0]._p.getparent().remove(cell.paragraphs[0]._p)
    for i, ln in enumerate(lines):
        par = cell.add_paragraph()
        par.paragraph_format.space_after = Pt(1)
        par.paragraph_format.space_before = Pt(1)
        par.paragraph_format.line_spacing = 1.3
        r = par.add_run(ln)
        r.font.size = Pt(9)
        r.font.color.rgb = RGBColor(0x2B, 0x2B, 0x2B)
        set_cjk(r, MONO, MONO)
    doc.add_paragraph().paragraph_format.space_after = Pt(4)
    return tbl


def shade(cell, hexcolor):
    tcpr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear")
    sh.set(qn("w:color"), "auto")
    sh.set(qn("w:fill"), hexcolor)
    tcpr.append(sh)


def table(doc, headers, rows, widths=None):
    tbl = doc.add_table(rows=1, cols=len(headers))
    tbl.style = "Table Grid"
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = tbl.rows[0]
    for i, htxt in enumerate(headers):
        cell = hdr.cells[i]
        shade(cell, "E04F1F")
        par = cell.paragraphs[0]
        par.paragraph_format.space_after = Pt(2)
        par.paragraph_format.space_before = Pt(2)
        r = par.add_run(htxt)
        r.font.size = Pt(9.5)
        r.bold = True
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        set_cjk(r)
    for ri, row in enumerate(rows):
        cells = tbl.add_row().cells
        for i, val in enumerate(row):
            cell = cells[i]
            if ri % 2 == 1:
                shade(cell, "FAF7F4")
            par = cell.paragraphs[0]
            par.paragraph_format.space_after = Pt(2)
            par.paragraph_format.space_before = Pt(2)
            par.paragraph_format.line_spacing = 1.3
            r = par.add_run(str(val))
            r.font.size = Pt(9)
            r.font.color.rgb = INK2
            set_cjk(r)
    if widths:
        for row in tbl.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(6)
    return tbl


def callout(doc, title, body):
    tbl = doc.add_table(rows=1, cols=1)
    cell = tbl.rows[0].cells[0]
    shade(cell, "FFF4EC")
    par = cell.paragraphs[0]
    par.paragraph_format.space_after = Pt(2)
    r = par.add_run(title)
    r.font.size = Pt(10)
    r.bold = True
    r.font.color.rgb = HOT
    set_cjk(r)
    par2 = cell.add_paragraph()
    par2.paragraph_format.space_after = Pt(2)
    par2.paragraph_format.line_spacing = 1.4
    r2 = par2.add_run(body)
    r2.font.size = Pt(9.5)
    r2.font.color.rgb = INK2
    set_cjk(r2)
    doc.add_paragraph().paragraph_format.space_after = Pt(6)
    return tbl


def pagebreak(doc):
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


# ---------- 文档 ----------
def build():
    shots = {s["file"]: s["note"] for s in json.load(open(META))}
    doc = Document()
    style_doc(doc)
    sec_setup(doc)

    # ===== 封面 =====
    for _ in range(3):
        doc.add_paragraph()
    p(doc, "FARS · IDE", 13, HOT, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, after=4)
    p(doc, "产品大纲与操作指南", 30, INK, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, after=6)
    p(doc, "面向实证金融论文写作的 AI 工作台", 12, INK2, align=WD_ALIGN_PARAGRAPH.CENTER, after=26)
    p(doc, "Financial Analysis & Research Studio", 10.5, INK4,
      align=WD_ALIGN_PARAGRAPH.CENTER, after=30)
    table(doc, ["项目", "说明"], [
        ["产品名称", "FARS · IDE（Financial Analysis & Research Studio）"],
        ["产品形态", "macOS 桌面应用（原生打包，离线运行，密钥本地存储）"],
        ["当前版本", "内测版 v0.9"],
        ["文档日期", "2026 年 11 月 25 日"],
        ["文档内容", "产品定位与能力总览 · 真实界面截图 · 分模块操作指南"],
        ["截图说明", "全部截图为生产实例实拍（127.0.0.1:8790，真实论文数据）"],
    ], widths=[3.4, 13.2])
    doc.add_paragraph()
    p(doc, "本文档中的所有界面截图均由自动化脚本在运行中的生产实例上实拍，"
           "未经修饰或拼接；文中涉及的建议文本、回归结果等均为该实例的真实运行产物。",
      9, INK4, align=WD_ALIGN_PARAGRAPH.CENTER, italic=True)
    pagebreak(doc)

    # ===== 1 产品定位 =====
    h1(doc, "一、", "产品定位与能力总览")
    p(doc, "FARS 是一款面向实证金融论文写作的桌面工作台。它解决的不是「让 AI 写论文」，"
           "而是「让每一句话都站在真实数据、真实文献和可复现的检验流程之上」。"
           "所有生成动作都必须先通过一道机械门禁：没有真实产物，就不允许往下走。")

    h2(doc, "1.1 核心设计原则")
    for head, detail in [
        ("真实产物优先　",
         "任何一节的生成，都要求先备齐该节依赖的真实文件（数据、回归表、文献 PDF）。"
         "缺产物时按钮置灰并说明缺什么，而不是先写一节再补证据。"),
        ("过程可复现　",
         "「备齐真实产物 → 派生大纲 → 逐节写作 → 完整性审计」四步闭环，"
         "每一步的状态、产物清单与审计结论都落盘可查。"),
        ("上下文真实　",
         "建议不是通用话术。每条修改建议都必须引用正文里前后文的具体措辞作为依据，"
         "并被禁止编造数据、文献或结论。"),
        ("人在回路　",
         "AI 给候选，人做决定。方向、语气、强度、笔法全部是旋钮，"
         "任何一次生成都可以先预览再确认，确认前不写盘。"),
    ]:
        bullet(doc, detail, bold_head=head)

    h2(doc, "1.2 能力矩阵")
    table(doc, ["能力域", "具体功能", "对应章节"], [
        ["论文工作台", "多篇论文并行管理，任务列表带状态与进度", "§3.1"],
        ["正文引擎", "八段结构（摘要/引言/文献/数据/方法/结果/稳健性/结论），逐节生成与编辑", "§3.2"],
        ["FAN HUD 方向盘", "扇形菜单可视化选择写作方向，指针移动实时预览候选", "§3.3"],
        ["选区改写", "左键选中正文任意一段，自动给出带依据的修改建议并即时改写落盘", "§3.4"],
        ["规格编辑器", "方向强度 / 语气 / 笔法旋钮，改动即时作用于预览", "§3.5"],
        ["可重现工作流", "四步闭环 + 完整性审计，机械比对数字口径", "§3.6"],
        ["文献与数据", "文献 PDF 与数据集查看器，检索、下载、就地查看", "§3.7"],
        ["导入导出", "docx / pdf / md / txt 导入为可编辑论文；导出 PDF 与 Word", "§3.8"],
    ], widths=[3.0, 10.6, 3.0])

    pagebreak(doc)

    # ===== 2 界面总览 =====
    h1(doc, "二、", "界面总览")
    p(doc, "FARS 采用三栏工作台布局：左侧是论文任务列表，中央是正文编辑区，"
           "右侧是随上下文变化的控制面板。所有面板共享同一份论文状态，任何一处改动立即反映到全局。")

    shot(doc, "02_workbench_paper.png",
         "图 1　论文工作台全貌：左栏任务列表、中间八段正文、右侧随选中内容变化的控制面板")

    h2(doc, "2.1 区域职责")
    table(doc, ["区域", "位置", "职责"], [
        ["顶栏", "最上方", "品牌标识、全局统计、服务状态（idle / 工作中）、刷新"],
        ["任务列表", "左侧", "全部论文条目，显示主题、期限、进度与状态徽章；支持右键菜单与搜索"],
        ["正文区", "中央", "八段结构的正文，按节组织；每节带状态、审计徽章与操作按钮"],
        ["控制面板", "右侧", "随选中内容切换：规格编辑器 / 可重现工作流 / 审计结论 / 文献数据"],
        ["光球（Orb）", "正文内悬浮", "拖动到某节即触发生成；双击并按住 0.5 秒展开方向扇面"],
        ["FAN HUD", "浮层", "扇形方向菜单；改写模式下复用作建议面板"],
    ], widths=[2.4, 2.0, 12.2])

    h2(doc, "2.2 首屏")
    shot(doc, "01_workbench_empty.png",
         "图 2　未打开论文时的首屏：左侧列表、中间提示区、右侧控制面板均就位")

    pagebreak(doc)

    # ===== 3 操作指南 =====
    h1(doc, "三、", "操作指南")

    # 3.1 任务列表
    h2(doc, "3.1 论文管理")
    numbered(doc, "①", "新建 / 导入",
             "顶栏「导入文件」支持 docx、pdf、md、txt，导入后自动解析为八段结构，"
             "可直接编辑。也可直接把文件拖进窗口。")
    numbered(doc, "②", "切换论文",
             "点击左侧任务列表条目即可打开。每条目显示主题、期限、进度与当前状态。")
    numbered(doc, "③", "论文级操作",
             "在条目上点右键，打开上下文菜单：重命名、导出 PDF、导出 Word、删除等。")
    shot(doc, "05_task_context_menu.png",
         "图 3　左侧任务列表的右键菜单，提供重命名、导出与删除等论文级操作")
    code_block(doc, [
        "操作路径：任务列表条目 → 右键 → 选择动作",
        "提示：删除不可撤销，执行前会有二次确认弹窗。",
    ])

    pagebreak(doc)

    # 3.2 正文
    h2(doc, "3.2 正文写作")
    numbered(doc, "①", "按节组织",
             "正文固定为八节：摘要 → 引言 → 文献综述 → 数据与变量 → 研究设计 → "
             "实证结果 → 稳健性检验 → 结论。每节独立状态：未生成 / 已生成 / 已编辑。")
    numbered(doc, "②", "生成某节",
             "点该节标题栏的「生成」按钮，或把光球拖到该节位置；"
             "「钉住」可把该节结果固定到右侧面板。")
    numbered(doc, "③", "编辑全文",
             "顶栏「编辑全文」进入全文编辑态；「撤销 / 重做 / 保存」在编辑态下可用，"
             "快捷键 Ctrl/⌘ + S 保存。")
    shot(doc, "03_manuscript.png",
         "图 4　正文编辑区：每节标题栏含状态、审计徽章，以及「编辑 / 生成 / 重置 / 钉住」四个操作")
    code_block(doc, [
        "常用快捷键：",
        "  ⌘/Ctrl + S      保存全文改动",
        "  双击光球并按住  0.5 秒展开 FAN HUD 方向扇面",
        "  插入模式开启后  正文任意位置单击即插入新段落",
    ])

    pagebreak(doc)

    # 3.3 FAN HUD
    h2(doc, "3.3 FAN HUD 写作方向扇面")
    p(doc, "FAN HUD 是一个浮在正文上方的扇形菜单。指针在扇面上移动时，"
           "每个方向候选实时预览在正文中；点击某一格即确认，"
           "该方向成为本论文后续所有生成与建议的约束。")
    shot(doc, "07_fanhud_direction.png",
         "图 5　FAN HUD 写作方向扇面：指针移动即时预览候选，右侧列表同步显示候选与依据")
    numbered(doc, "①", "打开", "顶栏「写作方向」按钮，或双击光球并按住 0.5 秒。")
    numbered(doc, "②", "浏览", "指针在扇面内移动，中心区显示当前方向预览，右侧列表同步高亮。")
    numbered(doc, "③", "调整强度", "Shift + ↑ / ↓ 调节方向强度（弱 / 中等 / 强），"
                                "代表该方向对整段的支配广度。")
    numbered(doc, "④", "确认", "点击扇格或按 Enter 写入方向；Esc 取消。")

    pagebreak(doc)

    # 3.4 选区改写
    h2(doc, "3.4 选区改写（逐句精修）")
    p(doc, "选区改写用于修改正文中已经存在的某一段文字。"
           "与「生成」不同，它不写新内容，而是在保留原句意思的前提下，"
           "按上下文给出一组可执行的修改方案，并可逐条应用。")
    numbered(doc, "①", "选中", "在正文里用左键选中一段文字（拖选或双击选词）。")
    numbered(doc, "②", "自动弹出", "松开左键即自动弹出 FAN HUD 改写面板，"
                                "后台同时计算基于上下文的修改建议。")
    numbered(doc, "③", "审阅建议", "每条建议包含「怎么改」与「依据」两部分。"
                                "依据会引用正文前后文的具体措辞，"
                                "而不是「加强逻辑」这类放之四海皆准的空话。")
    numbered(doc, "④", "应用", "移动指针预览，点「按此建议改写选中的文字」或直接按 Enter；"
                            "改写结果立即写回正文并落盘。")
    shot(doc, "08_selection_modify.png",
         "图 6　选区改写：左键选中正文后自动弹出的建议面板，逐条列出修改方案与其上下文依据")
    callout(doc, "首句 / 末句也能改",
            "选到某一节的第一句或最后一句时，本节内没有上文或下文。"
            "系统会自动跨章节借用上一章的结尾或下一章的开头作为语境；"
            "若确实位于全文首尾，则会依据论文标题、研究主题、写作方向与本节全文，"
            "改从「开篇点题」或「收束全文」的角度给出建议。")
    code_block(doc, [
        "操作路径：正文区 → 左键选中一段文字 → 松开 → 选择建议 → Enter 应用",
        "说明：改写只替换选中的那一段，前后文字不受影响；结果立即保存。",
    ])

    pagebreak(doc)

    # 3.5 规格编辑器
    h2(doc, "3.5 规格编辑器")
    p(doc, "右侧面板的规格编辑器把「怎么写」拆成可调的旋钮："
           "方向强度（该方向对整段的支配广度）、语气（严谨客观 / 学术克制 / 启发引导）、"
           "笔法（详尽展开 / 精炼聚焦）。改动即时生效于预览，无需重新生成。")
    shot(doc, "04_spec_editor.png",
         "图 7　规格编辑器：方向强度、语气与笔法旋钮，改动即时作用于预览")

    # 3.6 工作流
    h2(doc, "3.6 可重现工作流与完整性审计")
    p(doc, "四步闭环把「写论文」变成可核对的流程：")
    table(doc, ["步骤", "作用", "门禁"], [
        ["① 备齐真实产物", "收集该论文依赖的数据、回归表与文献 PDF", "缺产物则不允许进入下一步"],
        ["② 派生大纲", "基于真实产物推导章节骨架与论证链", "无真实产物则大纲不可用"],
        ["③ 逐节写作", "按节生成正文，每节受方向与规格约束", "未生成节会明确标出"],
        ["④ 完整性审计", "机械比对正文与产物之间的数字口径", "不一致项逐条列出"],
    ], widths=[3.2, 8.0, 5.4])
    p(doc, "审计环节的价值在于它是机械比对而非主观判断："
           "正文中出现的数字、样本区间与口径，会与真实回归产物逐一核对，"
           "不一致的地方直接列成清单，附定位。")
    code_block(doc, [
        "操作路径：右侧「可重现工作流」→ ① 备齐真实产物 → ② 派生大纲",
        "          → ③ 逐节写作 → ④ 完整性审计",
        "提示：每一步完成后状态会更新为已完成，可随时回头复查。",
    ])

    pagebreak(doc)

    # 3.7 文献数据
    h2(doc, "3.7 文献与数据查看器")
    p(doc, "文献 PDF / 数据集 / 已下载三个页签。点文献条目打开对应 PDF，"
           "点数据条目打开 CSV 表格或 HTML 预览，可直接在应用内查看原始依据。")
    shot(doc, "09_sources.png",
         "图 8　文献与数据查看器：文献 PDF、数据集与已下载三个页签，条目可就地打开查看")

    # 3.8 设置
    h2(doc, "3.8 设置")
    p(doc, "设置面板管理模型选择、API 接入、端口与生成参数，并可导出诊断日志。"
           "密钥保存在本机，不随文档或分发包外传。")
    shot(doc, "06_settings.png",
         "图 9　设置面板：模型选择、API 接入、端口、生成参数与诊断日志导出")

    pagebreak(doc)

    # ===== 4 设计要点 =====
    h1(doc, "四、", "设计要点")
    h2(doc, "4.1 FAN HUD：把「选方向」变成一次空间操作")
    p(doc, "传统做法是让用户从下拉框里读一串文字选项，然后凭记忆去理解每个方向的含义。"
           "FAN HUD 把它改成扇形：候选分布在角度上，指针移动即刻在正文中预览该方向的实际写法，"
           "半径对应强度。空间位置承担了「强度」与「类别」两个维度，"
           "用户不需要读完文字就能先感知差异。")

    h2(doc, "4.2 建议必须带依据")
    p(doc, "改写建议强制要求给出「依据」，且依据必须引用前后文的具体措辞。"
           "系统提示词明确禁止「加强逻辑」「提高严谨性」这类空泛建议，"
           "也禁止编造数据、文献或结论——没有数据时应建议补检验设计，而不是给出一个假数字。")
    p(doc, "实际运行中，系统对选中文本给出的建议形如：", after=4)
    bullet(doc, "「将『在梳理上述文献的基础上』改为『综合既有相关研究』，"
                "以避免本节开篇使用『上述文献』造成前文指代不明。」")
    bullet(doc, "依据：「所给摘要结尾主要说明数据、识别策略与检验设计，并未列出文献；"
                "本节首句直接以『上述文献』起笔，衔接对象需作概括化处理。」")

    h2(doc, "4.3 机械门禁")
    p(doc, "「没有真实产物就不许往下写」是 FARS 与普通 AI 写作工具最核心的差别。"
           "它把可信度从「模型大概说得对」转移到「流程上不允许含糊」，"
           "这也是完整性审计能够作为结论依据的前提。")

    pagebreak(doc)

    # ===== 5 技术 =====
    h1(doc, "五、", "技术形态与分发")
    table(doc, ["项", "说明"], [
        ["运行形态", "macOS 原生桌面应用（.app），双击启动，内置 Python 服务与静态前端"],
        ["后端", "Python 标准库 HTTP 服务，状态以 JSON 落盘，无外部数据库依赖"],
        ["前端", "单页应用，原生 JS + SVG（扇面为手写 SVG 几何计算），无框架依赖"],
        ["模型接入", "通过设置面板配置 API 接入，密钥本地保存，不随分发包外传"],
        ["分发", "桌面「FARS Dashboard 内测版」目录：.app 应用 + zip 压缩包 + 分发说明"],
        ["隐私", "分发包内不含任何真实论文数据与面板文件，仅含合成示例面板"],
    ], widths=[2.6, 14.0])

    p(doc, "文档结束。文中所有截图与示例文本均取自运行中的生产实例，"
           "可通过同样的操作路径复现。", 9, INK4, italic=True, before=14)

    doc.save(OUT)
    print("✅ 已生成:", OUT)
    print("   大小: %.1f MB" % (os.path.getsize(OUT) / 1024 / 1024))
    print("   段落数:", len(doc.paragraphs), " 表格数:", len(doc.tables),
          " 内嵌图片数:", len(doc.inline_shapes))


if __name__ == "__main__":
    build()
