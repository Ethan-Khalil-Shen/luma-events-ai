#!/bin/bash
# 停用 Luma Events AI 活动的每日定时任务。用法：bash uninstall.sh
#
# 不删除任何东西：
#   - 定时任务文件 ~/Library/LaunchAgents/local.luma-london-ai.plist 移到 <运行目录>/backup/，
#     launchd 以后就不会再加载它；
#   - 运行目录（配置、缓存、结果、日志）原样保留，
#     不需要时可以自己在 Finder 里移到废纸篓。
# 想重新启用：再运行一次 bash install.sh。
#
# 选项：--no-launchctl  不调用 launchctl（测试用）
# 测试用环境变量：LUMA_DIGEST_HOME、LUMA_LAUNCH_AGENTS_DIR

set -euo pipefail

HOME_DIR="${LUMA_DIGEST_HOME:-${HOME}/Library/Application Support/LumaLondonAI}"
AGENTS_DIR="${LUMA_LAUNCH_AGENTS_DIR:-${HOME}/Library/LaunchAgents}"
LABEL="local.luma-london-ai"
PLIST="${AGENTS_DIR}/${LABEL}.plist"
DOMAIN="gui/$(id -u)"
STAMP="$(date +%Y%m%d-%H%M%S)"
USE_LAUNCHCTL=1

for arg in "$@"; do
  case "${arg}" in
    --no-launchctl) USE_LAUNCHCTL=0 ;;
    -h|--help) sed -n '2,13p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "不认识的参数：${arg}（可用：--no-launchctl）" >&2; exit 2 ;;
  esac
done

if [ "${USE_LAUNCHCTL}" = 1 ] && launchctl print "${DOMAIN}/${LABEL}" >/dev/null 2>&1; then
  launchctl bootout "${DOMAIN}/${LABEL}"
  echo "已停止定时任务 ${LABEL}"
else
  echo "定时任务 ${LABEL} 没有在运行"
fi

if [ -e "${PLIST}" ]; then
  mkdir -p "${HOME_DIR}/backup"
  mv "${PLIST}" "${HOME_DIR}/backup/${LABEL}.plist-停用-${STAMP}"
  echo "已把 ${PLIST} 移到 ${HOME_DIR}/backup/"
else
  echo "没有找到 ${PLIST}，不用移"
fi

echo "运行目录保留在：${HOME_DIR}"
echo "（配置、缓存、结果都还在；不需要时可以自己在 Finder 里移到废纸篓）"
