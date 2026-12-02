#!/bin/bash
# 夜间批量补真稿（2026-11-30 第 1 项）
#
# 做法：调看板的 /api/queue/batch —— 看板自己选「磁盘上缺真稿」的任务并串行跑。
# 为什么不在这个脚本里直接跑 build_paper：
#   ① 构建必须走 launchctl GUI 会话（osascript）才有 ~/Desktop 的 TCC 权限；
#   ② 看板的队列是串行的（构建吃内存，并发会互相拖死）；
#   ③ 队列落盘，崩了能续跑，重启不丢。
#
# 剪枝：批量时剪掉 02_数据/ 里的派生宽表（~104MB/篇）。
#   140 篇全量 = 14.7GB，本机可用空间只有 ~15GB → 不剪必爆盘。
#   论文 / 图表 / 结果表 / 自检文件全部保留。

set -u
PORT="${FARS_PORT:-8790}"
# ⚠️ 2026-11-30 20:13 主人明确：「不要 140 篇，不要数量，要质量，删减到 10 篇」
#   → 夜间批量上限从 140/20 降到 **10**。
#   挑选策略是「质量优先轮转」（主题 × 预测期 × 因子集都铺开），
#   并且每篇构建后必须过**质量闸**（字数/章节/引用/图表/结果表/口径自检）才算数。
LIMIT="${FARS_NIGHTLY_LIMIT:-10}"
LOG="$HOME/.openclaw/workspace/tools/fars-dashboard/nightly_queue.log"

echo "=== nightly queue $(date '+%F %T') limit=$LIMIT ===" >> "$LOG"

# 先看计划（只算不排）—— 记下来便于回溯
curl -s -X POST "http://127.0.0.1:${PORT}/api/queue/plan" \
  -H 'content-type: application/json' \
  -d "{\"limit\":${LIMIT},\"onlyMissing\":true}" \
  --max-time 120 >> "$LOG" 2>&1
echo "" >> "$LOG"

# 入队（prune=true）
curl -s -X POST "http://127.0.0.1:${PORT}/api/queue/batch" \
  -H 'content-type: application/json' \
  -d "{\"limit\":${LIMIT},\"onlyMissing\":true,\"prune\":true}" \
  --max-time 120 >> "$LOG" 2>&1
echo "" >> "$LOG"

# 确保执行器在跑（入队会自动 kick；这里兜底，防 server 刚重启队列没被唤醒）
curl -s -X POST "http://127.0.0.1:${PORT}/api/queue/start" \
  -H 'content-type: application/json' -d '{}' --max-time 60 >> "$LOG" 2>&1
echo "" >> "$LOG"
echo "=== nightly queue submitted $(date '+%F %T') ===" >> "$LOG"

# ── 批次跑完后：全量同步飞书云文档文件夹（每个文章都更新一遍）──
# ⚠️ 2026-12-01 03:22 主人：「每一次更新完同步更新文件夹的每个文章」
#   → 队列是异步的，入队后本脚本就退出了，所以这里不能马上同步。
#   做法：等队列跑空（最多 4 小时），再调 sync_to_feishu.py 全量同步。
#   单篇的增量同步已经接在 build_worker 里（构建成功即刻推）。
SYNC_DIR="$(cd "$(dirname "$0")" && pwd)/feishu_sync"
if [ -f "$SYNC_DIR/sync_to_feishu.py" ]; then
  echo "=== nightly feishu sync: 等队列跑空 ===" >> "$LOG"
  _wait=0
  while [ "$_wait" -lt 14400 ]; do
    _busy=$(curl -s "http://127.0.0.1:${PORT}/api/queue" --max-time 30 \
      | /usr/bin/python3 -c "
import json,sys
try:
    j=json.load(sys.stdin)
    items=j.get('items') or []
    print(sum(1 for i in items if i.get('status') in ('pending','running')))
except Exception:
    print(0)
" 2>/dev/null || echo 0)
    [ "$_busy" = "0" ] && break
    sleep 60
    _wait=$((_wait+60))
  done
  echo "=== nightly feishu sync: 开始全量同步 ===" >> "$LOG"
  FARS_MIRROR="$(cd "$(dirname "$0")" && pwd)/state" \
    /usr/bin/python3 "$SYNC_DIR/sync_to_feishu.py" >> "$LOG" 2>&1
  echo "=== nightly feishu sync done $(date '+%F %T') ===" >> "$LOG"
fi
