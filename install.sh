#!/bin/bash
# BioScholar 一键安装（macOS / Linux；Windows 请在 WSL 中运行）
#
#   ./install.sh
#
# 在项目目录内创建独立的 Python 环境（.venv），不影响系统中的其他程序；可重复运行，不会覆盖已有配置。
# 可用环境变量：PYTHON（用指定的 Python 创建环境）
# 下载很慢时可使用国内镜像：
#   PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple npm_config_registry=https://registry.npmmirror.com ./install.sh

ROOT="$(cd "$(dirname "$0")" && pwd -P)"
cd "$ROOT" || exit 1
fail() { echo "错误: $1" >&2; exit 1; }

# ---------- 1. 检查 Python 与 Node.js ----------
py_ok() { "$1" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; }
if [ -n "$PYTHON" ]; then
    py_ok "$PYTHON" || fail "$PYTHON 不可用，或版本低于 3.10"
else
    for name in python3 python3.13 python3.12 python3.11 python3.10 python; do
        found="$(command -v "$name")"
        if [ -n "$found" ] && py_ok "$found"; then PYTHON="$found"; break; fi
    done
    [ -n "$PYTHON" ] || fail "需要 Python 3.10 或更高版本，请先安装: https://www.python.org/downloads/"
fi

command -v node >/dev/null && command -v npm >/dev/null \
    || fail "需要 Node.js，请先安装 LTS 版本: https://nodejs.org/"
node -e 'const [a, b] = process.versions.node.split(".").map(Number);
process.exit((a === 20 && b >= 19) || (a === 22 && b >= 12) || a > 22 ? 0 : 1)' \
    || fail "Node.js 版本过低（当前 $(node -v)），需要 20.19+ 或 22.12+: https://nodejs.org/"
echo "Python: $("$PYTHON" -V 2>&1 | cut -d' ' -f2)    Node.js: $(node -v)"

# ---------- 2. Python 依赖 ----------
echo "[1/4] 安装 Python 依赖（首次需下载几十个包，视网速可能要几分钟）..."
# 上次创建到一半被中断时，环境里没有 pip，需重建
if ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
    rm -rf .venv
    "$PYTHON" -m venv .venv \
        || { rm -rf .venv; fail "创建 Python 环境失败。Ubuntu / Debian 请先执行: sudo apt install python3-venv"; }
fi
.venv/bin/python -m pip install --disable-pip-version-check --prefer-binary -e . \
    || fail "Python 依赖安装失败，请检查网络后重新运行 ./install.sh"

# ---------- 3. 前端 ----------
echo "[2/4] 安装前端依赖..."
(cd web && npm ci --no-audit --no-fund --loglevel=error) || fail "前端依赖安装失败，请检查网络后重新运行 ./install.sh"
echo "[3/4] 构建网页..."
(cd web && npm run build) || fail "网页构建失败，请查看上面的输出"

# ---------- 4. 配置文件 ----------
echo "[4/4] 准备配置文件..."
[ -f config/default.yaml ] || cp config/default.example.yaml config/default.yaml || fail "无法创建 config/default.yaml"
if [ ! -f .env ]; then
    cp .env.example .env && chmod 600 .env || fail "无法创建 .env"
    if [ -t 0 ]; then
        echo
        echo "大模型功能（AI 检索、综述、问答）需要 API Key，普通检索不需要。"
        echo "免费获取 Groq 的 Key: https://console.groq.com/keys"
        read -rsp "粘贴 Key 后按回车（不会显示；直接回车可跳过，以后再填）: " KEY
        echo
        if [ -n "$KEY" ]; then
            KEY="$KEY" .venv/bin/python - <<'PY' || fail "写入 .env 失败"
import os, pathlib, re
path = pathlib.Path(".env")
line = "OPENAI_API_KEY=" + os.environ["KEY"].strip()
path.write_text(re.sub(r"(?m)^OPENAI_API_KEY=.*$", lambda _: line, path.read_text(encoding="utf-8")), encoding="utf-8")
PY
            echo "已保存到 .env"
        fi
    fi
fi

echo
echo "安装完成。启动: ./start.sh    然后用浏览器访问 http://localhost:25274"
