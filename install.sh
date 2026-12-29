#!/bin/bash
# 把 Luma Events AI 活动的每日整理装到这台 Mac 上（默认伦敦）。用法：bash install.sh
#
# 做的事：
#   1. 先跑一遍自带测试，不通过就停下；
#   2. 把程序复制到运行目录（默认 ~/Library/Application Support/LumaLondonAI/app）。
#      定时任务只读写这个目录：macOS 不让后台任务访问「文稿」文件夹；
#   3. 第一次安装时用 config.example.jsonc 放一份配置 config.jsonc；
#   4. 放一个命令行入口 <运行目录>/luma；
#   5. 写定时任务 ~/Library/LaunchAgents/local.luma-london-ai.plist 并启用：
#      每天 17:50 起尝试，18:30–22:30 每小时补一次；当天成功一次后，其余时段自动跳过。
#
# 不删除任何东西：已有的程序文件夹、命令行入口、定时任务文件会先移到 <运行目录>/backup/；
# 已有的配置和数据从不覆盖。
#
# 选项：--no-launchctl  只写文件，不启用定时任务（测试用）
# 测试用环境变量：LUMA_DIGEST_HOME（运行目录）、LUMA_LAUNCH_AGENTS_DIR

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="${LUMA_DIGEST_HOME:-${HOME}/Library/Application Support/LumaLondonAI}"
AGENTS_DIR="${LUMA_LAUNCH_AGENTS_DIR:-${HOME}/Library/LaunchAgents}"
LABEL="local.luma-london-ai"
PLIST="${AGENTS_DIR}/${LABEL}.plist"
PY="/usr/bin/python3"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="${HOME_DIR}/backup"
DOMAIN="gui/$(id -u)"
USE_LAUNCHCTL=1

for arg in "$@"; do
  case "${arg}" in
    --no-launchctl) USE_LAUNCHCTL=0 ;;
    -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "不认识的参数：${arg}（可用：--no-launchctl）" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }
fail() { printf '%s\n' "$*" >&2; exit 1; }

move_aside() {  # 把已有的文件或文件夹移到 backup/，不删除
  local src="$1" name="$2"
  mkdir -p "${BACKUP}"
  mv "${src}" "${BACKUP}/${name}-${STAMP}"
  say "  旧的 ${name} 已移到 ${BACKUP}/${name}-${STAMP}"
}

run_luma() {
  PYTHONPATH="${HOME_DIR}/app" PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 \
    "${PY}" -m luma_digest --home "${HOME_DIR}" "$@"
}

# ---------------------------------------------------------------- 0. 检查
[ "$(uname -s)" = "Darwin" ] || fail "这个安装脚本只支持 macOS。"
[ -x "${PY}" ] || fail "找不到 ${PY}（可以先运行 xcode-select --install 安装命令行工具）。"
"${PY}" -c 'import sys, zoneinfo; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || fail "需要 Python 3.9 或更新版本（${PY}）。"
[ -d "${PROJECT_DIR}/luma_digest" ] || fail "在 ${PROJECT_DIR} 里找不到 luma_digest/。"
[ -f "${PROJECT_DIR}/config.example.jsonc" ] || fail "在 ${PROJECT_DIR} 里找不到 config.example.jsonc。"
[ -f "${PROJECT_DIR}/templates/page-picks-tpl.tsx" ] || fail "找不到 templates/page-picks-tpl.tsx。"

say "运行目录：${HOME_DIR}"

# ---------------------------------------------------------------- 1. 测试
say "1/5 运行自带测试……"
(cd "${PROJECT_DIR}" && PYTHONDONTWRITEBYTECODE=1 "${PY}" -m unittest discover -s tests -t . -q) \
  || fail "测试没有通过，安装停止，什么都没有改。"

# ---------------------------------------------------------------- 2. 程序
say "2/5 复制程序……"
mkdir -p "${HOME_DIR}/state" "${HOME_DIR}/output" "${HOME_DIR}/logs"
if [ -e "${HOME_DIR}/app" ]; then move_aside "${HOME_DIR}/app" "app"; fi
mkdir -p "${HOME_DIR}/app/templates"
rsync -a --exclude '__pycache__' --exclude '*.pyc' "${PROJECT_DIR}/luma_digest/" "${HOME_DIR}/app/luma_digest/"
cp "${PROJECT_DIR}/templates/page-picks-tpl.tsx" "${HOME_DIR}/app/templates/page-picks-tpl.tsx"
VERSION="$(PYTHONPATH="${HOME_DIR}/app" PYTHONDONTWRITEBYTECODE=1 "${PY}" -c 'import luma_digest; print(luma_digest.__version__)')"
printf '版本：%s\n来源：%s\n安装时间：%s\n' "${VERSION}" "${PROJECT_DIR}" "$(date '+%Y-%m-%d %H:%M:%S')" \
  > "${HOME_DIR}/app/安装信息.txt"
say "  已复制 luma_digest ${VERSION} 到 ${HOME_DIR}/app"

# ---------------------------------------------------------------- 3. 配置
say "3/5 配置……"
if [ -e "${HOME_DIR}/config.jsonc" ]; then
  say "  保留你现有的配置：${HOME_DIR}/config.jsonc"
  if ! cmp -s "${HOME_DIR}/config.jsonc" "${PROJECT_DIR}/config.example.jsonc"; then
    say "  （它和项目里的 config.example.jsonc 不一样；需要项目里的新设置时，请对比后自己合并）"
  fi
else
  cp "${PROJECT_DIR}/config.example.jsonc" "${HOME_DIR}/config.jsonc"
  say "  已放好配置：${HOME_DIR}/config.jsonc（以后改偏好就改这个文件）"
fi

# ---------------------------------------------------------------- 4. 命令行入口
say "4/5 命令行入口……"
LUMA_CMD="${HOME_DIR}/luma"
if [ -e "${LUMA_CMD}" ]; then move_aside "${LUMA_CMD}" "luma"; fi
cat > "${LUMA_CMD}" <<EOF
#!/bin/bash
# Luma Events AI 活动的命令行入口（install.sh 生成）。例：luma run / luma status / luma open
export PYTHONPATH="${HOME_DIR}/app"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONIOENCODING=utf-8
exec /usr/bin/python3 -m luma_digest --home "${HOME_DIR}" "\$@"
EOF
chmod +x "${LUMA_CMD}"
say "  已生成 ${LUMA_CMD}"

# ---------------------------------------------------------------- 5. 定时任务
say "5/5 每日定时任务……"
mkdir -p "${AGENTS_DIR}"
if [ "${USE_LAUNCHCTL}" = 1 ] && launchctl print "${DOMAIN}/${LABEL}" >/dev/null 2>&1; then
  launchctl bootout "${DOMAIN}/${LABEL}"
  say "  已停止旧的定时任务"
fi
if [ -e "${PLIST}" ]; then move_aside "${PLIST}" "${LABEL}.plist"; fi
"${PY}" - "${PLIST}" "${HOME_DIR}" "${LABEL}" <<'PYEOF'
import plistlib
import sys

plist, home, label = sys.argv[1:4]
slots = [(17, 50), (18, 30), (19, 30), (20, 30), (21, 30), (22, 30)]
data = {
    "Label": label,
    "ProgramArguments": ["/usr/bin/python3", "-m", "luma_digest", "--home", home, "nightly"],
    "WorkingDirectory": home + "/app",
    "EnvironmentVariables": {"PYTHONPATH": home + "/app", "PYTHONIOENCODING": "utf-8",
                             "PYTHONDONTWRITEBYTECODE": "1"},
    "StartCalendarInterval": [{"Hour": h, "Minute": m} for h, m in slots],
    "RunAtLoad": True,
    "StandardOutPath": home + "/logs/nightly.log",
    "StandardErrorPath": home + "/logs/nightly.log",
    "Nice": 5,
}
with open(plist, "xb") as fh:  # "x": never overwrite (the old file was moved to backup/ above)
    plistlib.dump(data, fh)
PYEOF
plutil -lint "${PLIST}" >/dev/null || fail "生成的 ${PLIST} 格式不对，定时任务没有启用。"
if [ "${USE_LAUNCHCTL}" = 1 ]; then
  launchctl bootstrap "${DOMAIN}" "${PLIST}"
  launchctl print "${DOMAIN}/${LABEL}" >/dev/null || fail "定时任务没有成功启用，请看上面的报错。"
  say "  已启用：每天 17:50 起尝试，18:30–22:30 每小时补一次；当天成功一次后其余时段跳过。"
else
  say "  （--no-launchctl：只写了 ${PLIST}，没有启用）"
fi

# ---------------------------------------------------------------- 完成
say ""
run_luma status | sed 's/^/  /'
say ""
say "安装完成。常用命令（路径里有空格，要带引号）："
say "  现在就跑一次（第一次要抓全部详情和路程，约 10 分钟）：\"${LUMA_CMD}\" run"
say "  打开页面：\"${LUMA_CMD}\" open"
say "  查看状态：\"${LUMA_CMD}\" status"
say "  改偏好：${HOME_DIR}/config.jsonc"
say "  结果：${HOME_DIR}/output"
say "  日志：${HOME_DIR}/logs/nightly.log"
say "  停用定时任务：bash \"${PROJECT_DIR}/uninstall.sh\""
