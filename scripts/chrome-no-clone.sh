#!/bin/bash
# 自动化启动系统 Chrome 时关掉 MacAppCodeSignClone。Chrome 每次启动都会在
# $TMPDIR/../X/com.google.Chrome.code_sign_clone 复制一份约 2 GB 的应用；Remotion 用 SIGKILL 关浏览器，
# 正常退出也不清，副本只增不减（2026-11-04 实测）。浏览器本身和其他参数不变。
# 调用方已有 --disable-features 时并进同一个参数，避免覆盖它的列表。
chrome='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
args=()
merged=0
for a in "$@"; do
  case "$a" in
    --disable-features=*) args+=("$a,MacAppCodeSignClone"); merged=1 ;;
    *) args+=("$a") ;;
  esac
done
[ "$merged" = 1 ] || args+=(--disable-features=MacAppCodeSignClone)
exec "$chrome" "${args[@]}"
