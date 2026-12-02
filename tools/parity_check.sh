#!/usr/bin/env bash
# 指针层与原版 Spaceship 的对齐回归。
#
#   bash tools/parity_check.sh            # 跑全部检查
#   bash tools/parity_check.sh --quick    # 只跑 CSS 文本比对（不启动浏览器）
#
# 退出码：0 = 全部一致；1 = 有未基线化的差异；2 = 环境缺失（原版服务未起）
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="/usr/bin/python3"
QUICK=0
[ "${1:-}" = "--quick" ] && QUICK=1

ORIGIN="http://127.0.0.1:5199/spaceship/"
FARS="http://127.0.0.1:8790/"

fail=0

echo "############################################################"
echo "# 1/3  服务可用性"
echo "############################################################"
for pair in "原版:$ORIGIN" "FARS:$FARS"; do
  name="${pair%%:*}"; url="${pair#*:}"
  code=$(curl -s -m 8 -o /dev/null -w "%{http_code}" "$url" || echo "000")
  if [ "$code" = "200" ]; then
    echo "  ✓ $name  $url  ($code)"
  else
    echo "  ✗ $name  $url  ($code)"
    fail=2
  fi
done
[ "$fail" = "2" ] && { echo; echo "原版服务未启动 —— 先跑 spaceship 的 dev server"; exit 2; }

echo
echo "############################################################"
echo "# 2/3  CSS 文本语义比对"
echo "############################################################"
"$PY" "$HERE/parity_css.py" || fail=1

if [ "$QUICK" = "1" ]; then
  echo; echo "--quick：跳过运行时比对"
else
  echo
  echo "############################################################"
  echo "# 3/3  运行时计算样式比对（Playwright）"
  echo "############################################################"
  "$PY" "$HERE/parity_runtime.py" || fail=1
fi

echo
echo "############################################################"
if [ "$fail" = "0" ]; then
  echo "✓ 全部通过：指针层与原版一致"
else
  echo "✗ 存在未基线化的差异（退出码 ${fail}）"
fi
echo "############################################################"
exit "$fail"
