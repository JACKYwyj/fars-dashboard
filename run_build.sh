#!/bin/bash
# 通过 osascript 触发的 FARS 构建包装器。
#
# 背景：macOS TCC 不允许 launchd 守护进程直接读 ~/Desktop，但 osascript 的 shell
# 上下文有权限。因此看板用 osascript 调用本脚本，脚本再调用 build_paper.py
# （用 /usr/bin/python3 —— 它带 akshare，且 build_paper 依赖 pandas 2.x 的
# stack(future_stack=True)，homebrew py3.14/pandas3 不兼容）。
#
# 2026-11-30 新增（长程任务控制面，对标 ClawsGO 的 stopMessage）：
#   · 写 PID 文件 → 看板能真正**中断**一次正在跑的构建（之前只能等 2400s 超时）
#   · 支持「补充指令」轮询文件 → 运行途中可追加指令（对标 supplementMessage）
#
# 用法：run_build.sh <code> <topic> <proj_dir> <log_file> <done_file> [pid_file] [supp_dir]

set -u
CODE="$1"
TOPIC="$2"
PROJ="$3"
LOG="$4"
DONE="$5"
PIDFILE="${6:-}"
SUPPDIR="${7:-}"

# 2026-12-02：原先写死本机绝对路径（含用户名）→ 公开仓库不宜留。
#   改用 $HOME 展开，行为完全一致；也可用 FARS_BUILD_SCRIPT 覆盖。
SCRIPT="${FARS_BUILD_SCRIPT:-$HOME/.openclaw/workspace/skills/fars-paper/scripts/build_paper.py}"
# 2026-11-30：base 可用环境变量覆盖 —— 便于隔离测试绕开 ~/Desktop（TCC 权限）。
# 默认仍是生产目录，不传就是老行为。
BASE="${FARS_BASE:-$HOME/Desktop/FARS_Research}"

rm -f "$DONE"

# ⚠️ 幂等标记（2026-11-30）：`launchctl submit` 的 job 退出后会被 launchd
#   **自动重启** → 一次任务重复跑 6~23 遍完整构建（实测）。
#   改用 plist bootstrap 能治重复，但读不到 ~/Desktop（TCC 实测 READ FAIL）→ 不能换。
#   ⇒ 保留 submit，用标记让第二次运行空转退出（几毫秒，不做重活）。
#   标记名含 DONE 的 basename（run_id 唯一）→ 不同运行互不干扰。
IDEMP_MARK="${DONE}.done"
if [ -f "$IDEMP_MARK" ]; then
  echo "=== FARS build skip: 已有完成标记 ${IDEMP_MARK}（launchd 自动重启，空转退出） ==="
  echo "0" > "$DONE"
  exit 0
fi

{
  echo "=== FARS build start $(date '+%F %T') ==="
  echo "code=$CODE topic=$TOPIC proj=$PROJ"

  # ── 补充指令：看板在运行途中写入 SUPPDIR/<code>__<topic>.supplement.json ──
  # build_paper.py 会在每个步骤边界轮询它，把指令并入本篇的写作方向。
  # 这里只负责把目录传下去（通过环境变量），实际读取在 build_paper 里。
  export FARS_SUPPLEMENT_DIR="$SUPPDIR"

  # 后台跑 python，把 PID 写进 PIDFILE → 看板可 kill 它实现真正中断。
  # ⚠ 必须用 & + wait：直接前台跑拿不到子进程 PID，kill 不到。
  export FARS_BASE="$BASE"
  # 数据目录覆盖（隔离测试绕开 ~/Desktop 的 TCC 限制）；未设置则用默认
  if [ -n "${FARS_DATA_DIR:-}" ]; then
    export FARS_DATA_DIR
  fi
  # --prune-wide: 构建成功后删掉 02_数据/ 里的派生宽表（约 104MB/篇）。
  # 批量重跑 140 篇需要 ~14.7GB，本机可用空间不足 → 不剪必爆盘。
  PRUNE_FLAG=""
  if [ "${FARS_PRUNE_WIDE:-0}" = "1" ]; then
    PRUNE_FLAG="--prune-wide"
  fi
  /usr/bin/python3 "$SCRIPT" --code "$CODE" --topic "$TOPIC" --base "$BASE" --outdir "$PROJ" $PRUNE_FLAG &
  PY_PID=$!
  if [ -n "$PIDFILE" ]; then
    echo "$PY_PID" > "$PIDFILE"
  fi
  wait "$PY_PID"
  rc=$?
  echo "=== exit code: $rc ==="
  echo "$rc" > "$DONE"
  # 写幂等标记（launchd 若重启本 job，看到它就空转退出）
  touch "$IDEMP_MARK" 2>/dev/null || true
  if [ -n "$PIDFILE" ]; then
    rm -f "$PIDFILE"
  fi
  exit $rc
} >> "$LOG" 2>&1
