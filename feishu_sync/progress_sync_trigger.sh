#!/bin/bash
# Meta腾讯比较研究 → 飞书看板 自动同步触发器
# launchd WatchPaths 检测到项目文件变动后调用本脚本。
# 防抖：sleep 后检查是否还有更多变动，避免连续写文件时反复推送。
set -u

LOG_DIR="$HOME/.openclaw/workspace/state"
mkdir -p "$LOG_DIR"
OUT="$LOG_DIR/progress_sync_launchd.log"

# 防抖 20 秒
sleep 20

# 同一分钟内的重复触发跳过
LOCK="$LOG_DIR/.progress_sync.lock"
if mkdir "$LOCK" 2>/dev/null; then
    cd "$HOME/.openclaw/workspace/tools/fars-dashboard/feishu_sync" || exit 1
    /usr/bin/python3 progress_sync.py >>"$OUT" 2>&1
    rc=$?
    rmdir "$LOCK" 2>/dev/null
    echo "[$(date '+%F %T')] exit=$rc" >>"$OUT"
else
    echo "[$(date '+%F %T')] skipped (lock held)" >>"$OUT"
fi
