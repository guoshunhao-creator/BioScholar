#!/bin/bash
# BioScholar 启动脚本
#
#   ./start.sh        前台启动，终端实时显示服务器输出，按 Ctrl+C 停止
#   ./start.sh dev    开发模式：前端改动即时生效（后端端口 28922）
#   ./start.sh bg     后台启动，关闭终端不影响，用 ./stop.sh 停止（可与 dev 同用）
#
# 浏览器访问 http://localhost:25274
#
# 本机专用的设置（如 PYTHON 路径）可写在 start.local.sh 中，该文件不提交到 git
# 可用环境变量：PYTHON（Python 路径）、PORT（访问端口，缺省 25274）、
#              BIND_HOST（监听地址；缺省：关闭登录时仅本机，开启登录时局域网可访问）、
#              BIOSCHOLAR_DATA_DIR（数据目录，优先于配置文件）

ROOT="$(cd "$(dirname "$0")" && pwd -P)"
cd "$ROOT" || exit 1

[ -f "$ROOT/start.local.sh" ] && . "$ROOT/start.local.sh"

MODE="prod"
BACKGROUND=""
for arg in "$@"; do
    case "$arg" in
        dev) MODE="dev" ;;
        bg)  BACKGROUND=1 ;;
        *)   echo "错误: 未知参数 $arg，用法: ./start.sh [dev] [bg]" >&2; exit 1 ;;
    esac
done
PORT="${PORT:-25274}"
DEV_API_PORT=28922          # 与 web/vite.config.ts 中的代理端口一致
RUN_DIR="$ROOT/data/run"    # 日志目录（data 不参与 mutagen 同步）
LOG="$RUN_DIR/server.log"
WEB_LOG="$RUN_DIR/web.log"

fail() { echo "错误: $1" >&2; exit 1; }

case "$MODE" in
    prod) API_PORT="$PORT" ;;
    dev)  API_PORT="$DEV_API_PORT"; PORT=25274 ;;
esac

mkdir -p "$RUN_DIR" || fail "无法创建 $RUN_DIR"

# ---------- 1. 是否已在运行 ----------
RUNNING="$(bash "$ROOT/stop.sh" --list)"
if [ -n "$RUNNING" ]; then
    echo "BioScholar 已有进程在运行："
    echo "$RUNNING"
    echo "如需重启，请执行: ./stop.sh && ./start.sh"
    exit 0
fi

for p in "$PORT" "$API_PORT"; do
    if command -v lsof >/dev/null && lsof -nP -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1; then
        lsof -nP -iTCP:"$p" -sTCP:LISTEN
        fail "端口 $p 已被其他程序占用（见上）。可换端口启动: PORT=25280 ./start.sh"
    fi
done

# ---------- 2. Python 环境 ----------
MODULES="fastapi, uvicorn, httpx, yaml, dotenv, certifi, pydantic, langchain_core, sqlalchemy, jose"
if [ -z "$PYTHON" ]; then
    for candidate in \
        "$ROOT/.venv/bin/python" \
        "${CONDA_EXE:+$(dirname "$(dirname "$CONDA_EXE")")/envs/bioscholar/bin/python}" \
        "$(command -v python3)" "$(command -v python)"; do
        if [ -n "$candidate" ] && [ -x "$candidate" ]; then
            PYTHON="$candidate"
            break
        fi
    done
fi
[ -n "$PYTHON" ] || fail "未找到 Python"
echo "Python: $PYTHON"
if ! IMPORT_ERR="$("$PYTHON" -c "import $MODULES" 2>&1)"; then
    echo "$IMPORT_ERR" | tail -1 >&2
    fail "Python 依赖不完整，请先运行 ./install.sh；使用自己的环境时执行: \"$PYTHON\" -m pip install -e \"$ROOT\""
fi
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

# ---------- 3. 数据目录 ----------
# 配置文件里的目录在本机不可用时（例如写的是另一台机器的路径），改用项目下的 data/
if [ -z "$BIOSCHOLAR_DATA_DIR" ]; then
    DATA_DIR="$("$PYTHON" -c "from bioscholars.config import load_config, get_data_dir; print(get_data_dir(load_config()))")" \
        || fail "读取 config/default.yaml 失败，请检查格式"
    if ! mkdir -p "$DATA_DIR" 2>/dev/null || [ ! -w "$DATA_DIR" ]; then
        echo "提示: 配置的数据目录 $DATA_DIR 在本机不可用，改用 $ROOT/data"
        export BIOSCHOLAR_DATA_DIR="$ROOT/data"
    fi
fi

# 关闭登录时只监听本机，避免同一网络的其他人直接使用
if [ -z "$BIND_HOST" ]; then
    AUTH="$("$PYTHON" -c "from bioscholars.config import load_config; print(load_config().auth.enabled)")"
    if [ "$AUTH" = "True" ]; then BIND_HOST="0.0.0.0"; else BIND_HOST="127.0.0.1"; fi
fi

# ---------- 4. 前端 ----------
if [ "$MODE" = "dev" ]; then
    command -v npm >/dev/null || fail "开发模式需要 Node.js"
    [ -d web/node_modules ] || fail "前端依赖未安装，请执行: cd \"$ROOT/web\" && npm install"
else
    NEED_BUILD=""
    if [ ! -f web/dist/index.html ]; then
        NEED_BUILD=1
    elif [ -n "$(find web/src web/public web/index.html web/package.json web/vite.config.ts web/tsconfig.app.json tools/llm_monitor/frontend \
                 -type f -newer web/dist/index.html 2>/dev/null | head -1)" ]; then
        NEED_BUILD=1
    fi
    if [ -n "$NEED_BUILD" ]; then
        if command -v npm >/dev/null && [ -d web/node_modules ]; then
            echo "前端有更新，正在构建..."
            if ! (cd web && npm run build) >"$WEB_LOG" 2>&1; then
                tail -20 "$WEB_LOG" >&2
                fail "前端构建失败，完整日志: $WEB_LOG"
            fi
        elif [ -f web/dist/index.html ]; then
            echo "提示: 前端代码有更新，但缺少 Node.js 或 web/node_modules，暂用旧版页面"
        else
            fail "前端尚未构建，请先运行 ./install.sh"
        fi
    fi
fi

# ---------- 5. 启动 ----------
export PYTHONUNBUFFERED=1    # 输出不缓存，立即显示
run_server() {
    exec "$PYTHON" -m uvicorn bioscholars.server.app:app --host "$BIND_HOST" --port "$API_PORT"
}
run_web() {
    cd web && exec npx vite --port "$PORT" --strictPort
}

WEB_PID=""
if [ -n "$BACKGROUND" ]; then
    trap '' HUP    # 关闭终端时不退出（子进程会继承）
    run_server >"$LOG" 2>&1 </dev/null &
    SERVER_PID=$!
    if [ "$MODE" = "dev" ]; then
        run_web >"$WEB_LOG" 2>&1 </dev/null &
        WEB_PID=$!
    fi
else
    # 前台：输出同时显示在终端并写入日志；Ctrl+C 或关闭终端时停止全部进程
    cleanup() {
        trap '' INT TERM HUP
        echo
        bash "$ROOT/stop.sh"
        exit 0
    }
    trap cleanup INT TERM HUP
    run_server > >(trap '' INT TERM HUP; exec tee "$LOG") 2>&1 </dev/null &
    SERVER_PID=$!
    if [ "$MODE" = "dev" ]; then
        run_web > >(trap '' INT TERM HUP; exec tee "$WEB_LOG") 2>&1 </dev/null &
        WEB_PID=$!
    fi
fi

echo "正在启动..."
READY=""
for _ in $(seq 1 60); do
    kill -0 "$SERVER_PID" 2>/dev/null || break
    [ -z "$WEB_PID" ] || kill -0 "$WEB_PID" 2>/dev/null || break
    if curl -fs -m 2 "http://127.0.0.1:$API_PORT/api/config" >/dev/null 2>&1 \
        && curl -s -m 2 -o /dev/null "http://localhost:$PORT/"; then
        READY=1
        break
    fi
    sleep 1
done

if [ -z "$READY" ]; then
    if [ -n "$BACKGROUND" ]; then
        tail -20 "$LOG" >&2
        [ "$MODE" = "dev" ] && tail -10 "$WEB_LOG" >&2
    fi
    bash "$ROOT/stop.sh" >/dev/null 2>&1
    fail "启动失败，原因见上方输出。完整日志: $LOG"
fi

echo "=========================================="
echo "  BioScholar 已启动"
echo "  浏览器访问: http://localhost:$PORT"
if [ -n "$BACKGROUND" ]; then
    echo "  查看日志:   tail -f \"$LOG\""
    echo "  停止服务:   ./stop.sh"
else
    echo "  停止服务:   按 Ctrl+C（以下为服务器实时输出）"
fi
echo "=========================================="

[ -n "$BACKGROUND" ] && exit 0

# 保持在前台，直到服务器退出
wait "$SERVER_PID"
CODE=$?
bash "$ROOT/stop.sh" >/dev/null 2>&1
fail "服务器已退出（代码 $CODE），完整日志: $LOG"
