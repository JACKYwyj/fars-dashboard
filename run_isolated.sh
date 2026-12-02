#!/bin/bash
# 隔离测试环境 —— 浏览器交互测试专用，**完全不碰生产论文数据**。
#
# 为什么需要：实测两次在浏览器里做交互测试（插入模式 / 拖动）都污染了
# 生产论文 FE111212 的 intro，只能靠模板确定性重算手工还原。
# 根因是测试与生产共用同一份 state/papers/。
#
# 用法：
#   ./run_isolated.sh start     启动隔离实例（端口 8791）
#   ./run_isolated.sh stop      停掉
#   ./run_isolated.sh status    看状态
#   ./run_isolated.sh reset     把隔离状态重置成生产状态的副本
#
# 隔离实例的 state 目录：state-test/（与生产的 state/ 完全分开）
# 端口：8791（生产是 8790，不冲突）

set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROD_STATE="$HERE/state"
TEST_STATE="$HERE/state-test"
PORT="${FARS_TEST_PORT:-8791}"

mkdir -p "$TEST_STATE/papers"

reset_state() {
  rm -rf "$TEST_STATE"
  mkdir -p "$TEST_STATE/papers"
  # 只复制**论文状态**，不复制大文件（panel.npz 30MB / esg.csv）
  if [ -d "$PROD_STATE/papers" ]; then
    cp "$PROD_STATE/papers"/*.json "$TEST_STATE/papers/" 2>/dev/null || true
  fi
  for f in steering.json _进度追踪.json _已完成.txt; do
    [ -f "$PROD_STATE/$f" ] && cp "$PROD_STATE/$f" "$TEST_STATE/$f" || true
  done
  # 回归面板等**只读大数据**用软链指回生产 → 既能跑预览，又不会被测试写坏
  for f in panel.npz panel_meta.json px.npz px_meta.json esg.csv _PDF校验清单.csv _引用核验总报告.md; do
    [ -f "$PROD_STATE/$f" ] && ln -sf "$PROD_STATE/$f" "$TEST_STATE/$f"
  done
  echo "已重置隔离状态 → $TEST_STATE"
}

start() {
  if [ ! -f "$TEST_STATE/papers/.keep" ]; then
    reset_state
    touch "$TEST_STATE/papers/.keep"
  fi
  FARS_STATE_DIR="$TEST_STATE" FARS_PORT="$PORT" \
    nohup python3 "$HERE/server.py" > "$TEST_STATE/server.log" 2>&1 &
  echo $! > "$TEST_STATE/server.pid"
  sleep 1.5
  if curl -s -m 3 "http://127.0.0.1:$PORT/health" | grep -q ok; then
    echo "隔离实例已启动 → http://127.0.0.1:$PORT/  (PID $(cat "$TEST_STATE/server.pid"))"
    echo "  状态目录: $TEST_STATE"
  else
    echo "启动失败，日志："
    tail -20 "$TEST_STATE/server.log"
    exit 1
  fi
}

stop() {
  if [ -f "$TEST_STATE/server.pid" ]; then
    kill "$(cat "$TEST_STATE/server.pid")" 2>/dev/null || true
    rm -f "$TEST_STATE/server.pid"
    echo "已停止隔离实例"
  else
    pkill -f "FARS_STATE_DIR=$TEST_STATE" 2>/dev/null || true
    echo "未找到 PID，已尝试按环境变量清理"
  fi
}

status() {
  echo -n "隔离实例 health: "
  curl -s -m 3 "http://127.0.0.1:$PORT/health" || echo "(未运行)"
  echo
  echo -n "生产实例 health: "
  curl -s -m 3 "http://127.0.0.1:8790/health" || echo "(未运行)"
  echo
  echo "隔离论文数: $(ls "$TEST_STATE/papers"/*.json 2>/dev/null | wc -l | tr -d ' ')"
  echo "生产论文数: $(ls "$PROD_STATE/papers"/*.json 2>/dev/null | wc -l | tr -d ' ')"
}

case "${1:-status}" in
  start)  start ;;
  stop)   stop ;;
  reset)  reset_state ;;
  status) status ;;
  *) echo "用法: $0 {start|stop|reset|status}"; exit 1 ;;
esac
