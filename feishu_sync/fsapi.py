#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""飞书开放平台最小客户端（自建 app 直连）。

为什么不用插件 MCP：插件工具只在 OpenClaw 会话里可用，
自动化同步（构建完立刻推文档）必须由脚本自己发 HTTP 请求。
凭据从 ~/.openclaw/openclaw.json 的 channels.feishu 读取（appId/appSecret）。
"""
import json
import os
import urllib.error
import urllib.request

API = "https://open.feishu.cn/open-apis"


def _cfg():
    p = os.path.expanduser("~/.openclaw/openclaw.json")
    d = json.load(open(p, encoding="utf-8"))
    ch = ((d.get("channels") or {}).get("feishu") or {})
    aid, sec = ch.get("appId"), ch.get("appSecret")
    if not aid or not sec:
        raise RuntimeError("openclaw.json 里没有 channels.feishu.appId/appSecret")
    return aid, sec


def token():
    aid, sec = _cfg()
    body = json.dumps({"app_id": aid, "app_secret": sec}).encode()
    req = urllib.request.Request(
        API + "/auth/v3/tenant_access_token/internal", data=body,
        headers={"Content-Type": "application/json; charset=utf-8"})
    j = json.load(urllib.request.urlopen(req, timeout=30))
    if j.get("code") != 0:
        raise RuntimeError("取 token 失败: %s %s" % (j.get("code"), j.get("msg")))
    return j["tenant_access_token"]


def call(method, path, payload=None, params=None, tk=None):
    """调用飞书开放平台接口。返回 data 段；失败抛异常（带 code/msg）。"""
    tk = tk or token()
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + tk,
        "Content-Type": "application/json; charset=utf-8",
    })
    try:
        j = json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError("HTTP %s %s: %s" % (e.code, path, body[:300]))
    if j.get("code") not in (0, None):
        raise RuntimeError("%s → code=%s msg=%s" % (path, j.get("code"), j.get("msg")))
    return j.get("data") or {}


import urllib.parse  # noqa: E402  （call 用得到）


def create_folder(name, folder_token=None):
    payload = {"name": name, "folder_token": folder_token or ""}
    return call("POST", "/drive/v1/files/create_folder", payload)


def list_files(folder_token=None, page_size=100):
    params = {"page_size": page_size}
    if folder_token:
        params["folder_token"] = folder_token
    d = call("GET", "/drive/v1/files", params=params)
    return d.get("files") or []


def create_doc(title, folder_token=None, content=None):
    """新建 docx 并可同时写入 markdown 内容。

    飞书 API：POST /docx/v1/documents 创建；再 POST /docx/v1/documents/{id}/blocks/{block_id}/children 写内容。
    """
    payload = {"title": title, "folder_token": folder_token or ""}
    d = call("POST", "/docx/v1/documents", payload)
    doc_id = d.get("document", {}).get("document_id") or d.get("document_id")
    if not doc_id:
        raise RuntimeError("建文档没拿到 document_id: %s" % d)
    if content:
        write_markdown(doc_id, content)
    return doc_id


def doc_blocks(doc_id, page_size=500):
    out, pt = [], None
    while True:
        params = {"page_size": page_size}
        if pt:
            params["page_token"] = pt
        d = call("GET", "/docx/v1/documents/%s/blocks" % doc_id, params=params)
        out.extend(d.get("items") or [])
        if not d.get("has_more"):
            break
        pt = d.get("page_token")
        if not pt:
            break
    return out


def delete_doc(doc_id):
    try:
        call("DELETE", "/docx/v1/documents/%s" % doc_id)
        return True
    except Exception as e:
        return False


def write_markdown(doc_id, markdown, parent_block_id=None):
    """把 markdown 写进文档（清空后重写）。返回 block_id 数量。"""
    # 1) 清空已有内容
    # ⚠️ 2026-12-01 03:38 修（真 bug）：重写时内容**翻倍**。
    #   实测踩了三种错法：
    #     ① DELETE .../blocks/{id}/children            → 删的是子块，块本身还在
    #     ② DELETE .../blocks/{id}                     → 404 "page not found"
    #     ③ DELETE .../blocks/{id}/children/batch_delete **✅**（+start_index/end_index）
    #   用 batch_delete 一次删掉根块下**全部子块** → 真正清空 → 重写不追加。
    try:
        _n = len([b for b in doc_blocks(doc_id) if b.get("parent_id") == doc_id])
        if _n:
            call("DELETE",
                 "/docx/v1/documents/%s/blocks/%s/children/batch_delete" % (doc_id, doc_id),
                 {"start_index": 0, "end_index": _n})
    except Exception:
        # 兜底：逐块删（batch_delete 不可用时）
        try:
            for b in doc_blocks(doc_id):
                bid = b.get("block_id")
                if not bid or bid == doc_id:
                    continue
                if b.get("block_type") == 1:
                    continue
                try:
                    call("DELETE", "/docx/v1/documents/%s/blocks/%s" % (doc_id, bid))
                except Exception:
                    pass
        except Exception:
            pass

    # 2) 根块 id = document_id
    root = doc_id
    # 3) markdown → blocks
    blocks = md_to_blocks(markdown)
    n = 0
    for i in range(0, len(blocks), 50):
        chunk = blocks[i:i + 50]
        call("POST", "/docx/v1/documents/%s/blocks/%s/children" % (doc_id, root),
             {"children": chunk, "index": i})
        n += len(chunk)
    return n


def md_to_blocks(md):
    """markdown → 飞书 docx block 列表（只支持标题/段落/列表/引用/代码）。"""
    out = []
    lines = (md or "").split("\n")
    i = 0
    while i < len(lines):
        ln = lines[i]
        st = ln.strip()
        if not st:
            i += 1
            continue
        # 代码块
        if st.startswith("```"):
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append({"block_type": 14,
                        "code": {"elements": [{"text_run": {"content": "\n".join(buf)}}],
                                 "style": {"language": 1, "wrap": True}}})
            continue
        # 标题
        if st.startswith("#"):
            m = 0
            while st.startswith("#") and m < 9:
                st = st[1:]
                m += 1
            st = st.strip()
            # ⚠️ 飞书严格校验两件事（实测踩了 3 次）：
            #   ① 每个块只能带**它自己那一个**类型字段（塞全部 heading 会 400）。
            #   ② block_type 映射不是「标题级数 = block_type」：
            #      page=1, text=2, heading1..9 = 3..11, bullet=12, ordered=13,
            #      code=14, quote=15
            #      实测 heading1 用 block_type=2 → 1770029 "block not support to create"。
            _lvl = m if 1 <= m <= 9 else 9
            _bt = _lvl + 2
            out.append({"block_type": _bt,
                        "heading%d" % _lvl: {"elements": [{"text_run": {"content": st}}]}})
            i += 1
            continue
        # 引用（quote 的 block_type 是 15，不是 3）
        if st.startswith(">"):
            out.append({"block_type": 15,
                        "quote": {"elements": [{"text_run": {"content": st.lstrip("> ").strip()}}]}})
            i += 1
            continue
        # 无序列表（bullet=12）
        if st.startswith("- ") or st.startswith("* "):
            out.append({"block_type": 12,
                        "bullet": {"elements": [{"text_run": {"content": st[2:].strip()}}]}})
            i += 1
            continue
        # 有序列表
        if st[:1].isdigit() and (". " in st[:4] or ") " in st[:4]):
            body = st.split(" ", 1)[1] if " " in st else st
            out.append({"block_type": 13,
                        "ordered": {"elements": [{"text_run": {"content": body}}]}})
            i += 1
            continue
        # 段落（连续非空行合并成一段）
        buf = [st]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if (not nxt or nxt.startswith("#") or nxt.startswith(">")
                    or nxt.startswith("- ") or nxt.startswith("* ")
                    or nxt.startswith("```") or (nxt[:1].isdigit() and ". " in nxt[:4])):
                break
            buf.append(nxt)
            i += 1
        out.append({"block_type": 2,
                    "text": {"elements": [{"text_run": {"content": " ".join(buf)}}]}})
    return out


def grant_edit(doc_id, open_id=None):
    """给指定人加编辑权限（可选）。"""
    if not open_id:
        return False
    try:
        call("POST", "/drive/v1/permissions/%s/members" % doc_id,
             {"member_type": "openid", "member_id": open_id, "perm": "edit"})
        return True
    except Exception:
        return False
