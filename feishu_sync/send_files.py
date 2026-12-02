#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把本地文件发到飞书会话（IM 文件上传 + 消息发送）。

为什么不用 message 插件工具：附件要走飞书 IM 的 file_key 流程
（先 /im/v1/files 拿 file_key，再以 msg_type=file 发消息）。

用法：python3 send_files.py <open_id> <file1> [file2 ...]
"""
import json
import mimetypes
import os
import sys
import urllib.parse
import urllib.request
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fsapi

API = fsapi.API


def upload_file(tk, path, file_type):
    """上传到飞书云空间，返回 file_key。"""
    name = os.path.basename(path)
    size = os.path.getsize(path)
    # 1) 申请上传
    data = {
        "file_name": name,
        "file_size": str(size),
        "type": file_type,
    }
    url = API + "/im/v1/files"
    req = urllib.request.Request(
        url, data=json.dumps(data).encode(), method="POST",
        headers={"Authorization": "Bearer " + tk,
                 "Content-Type": "application/json; charset=utf-8"})
    j = json.load(urllib.request.urlopen(req, timeout=60))
    if j.get("code") != 0:
        raise RuntimeError("申请上传失败: %s %s" % (j.get("code"), j.get("msg")))
    up = j["data"]["upload_url"]
    # 2) 实际 PUT 文件内容
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    with open(path, "rb") as f:
        body = f.read()
    req2 = urllib.request.Request(
        up, data=body, method="PUT",
        headers={"Authorization": "Bearer " + tk,
                 "Content-Type": ctype,
                 "Content-Length": str(len(body))})
    j2 = json.load(urllib.request.urlopen(req2, timeout=180))
    if j2.get("code") not in (0, None):
        raise RuntimeError("上传失败: %s %s" % (j2.get("code"), j2.get("msg")))
    return j["data"]["file_key"]


def send_file_msg(tk, open_id, file_key):
    content = {"file_key": file_key}
    payload = {
        "receive_id": open_id,
        "msg_type": "file",
        "content": json.dumps(content, ensure_ascii=False),
    }
    url = API + "/im/v1/messages?receive_id_type=open_id"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), method="POST",
        headers={"Authorization": "Bearer " + tk,
                 "Content-Type": "application/json; charset=utf-8"})
    j = json.load(urllib.request.urlopen(req, timeout=60))
    if j.get("code") != 0:
        raise RuntimeError("发送失败: %s %s" % (j.get("code"), j.get("msg")))
    return j["data"]["message_id"]


FTYPE = {".pdf": "pdf", ".docx": "doc", ".doc": "doc",
         ".xlsx": "xls", ".xls": "xls", ".pptx": "ppt", ".ppt": "ppt",
         ".zip": "zip", ".png": "png", ".jpg": "png", ".jpeg": "png"}


def main():
    if len(sys.argv) < 3:
        print("用法: send_files.py <open_id> <file1> [file2 ...]")
        return 1
    open_id = sys.argv[1]
    files = sys.argv[2:]
    tk = fsapi.token()
    for p in files:
        p = os.path.expanduser(p)
        if not os.path.exists(p):
            print("  ❌ 不存在: %s" % p)
            continue
        ext = os.path.splitext(p)[1].lower()
        ft = FTYPE.get(ext, "stream")
        key = upload_file(tk, p, ft)
        mid = send_file_msg(tk, open_id, key)
        print("  ✅ 已发送: %s  (%s, %.1f MB)  msg=%s"
              % (os.path.basename(p), ft, os.path.getsize(p) / 1048576, mid))
    return 0


if __name__ == "__main__":
    sys.exit(main())
