#!/bin/bash
# BioScholar 停止脚本：关闭本项目的所有进程，包括以前遗留在后台的
#
#   ./stop.sh          停止
#   ./stop.sh --list   只列出本项目的进程，不关闭
#
# 判断依据：命令属于本项目的后端 / 前端 / 命令行工具，并且工作目录在本项目内；
# 这些进程的子进程也一并关闭。其他项目、编辑器、终端不受影响。

ROOT="$(cd "$(dirname "$0")" && pwd -P)"

# 进程的工作目录（Linux 读 /proc，macOS 用 lsof）
cwd_of() {
    if [ -e "/proc/$1/cwd" ]; then
        readlink "/proc/$1/cwd" 2>/dev/null
    else
        lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p'
    fi
}

in_project() {
    case "$1" in
        "$ROOT"|"$ROOT"/*) return 0 ;;
        *) return 1 ;;
    esac
}

# 输出本项目的进程号（每行一个），含子进程
find_pids() {
    local table roots="" pid ppid cmd all added
    table="$(ps -axww -o pid=,ppid=,command=)"

    while read -r pid ppid cmd; do
        [ "$pid" = "$$" ] && continue
        case "$cmd" in
            # 查看日志、编辑文件等命令里也可能出现这些字样，排除
            tail\ *|less\ *|grep\ *|vi\ *|vim\ *|nano\ *|*stop.sh*|*start.sh*) continue ;;
            # 终端本身不算（它启动的程序会单独识别）
            bash*|-bash*|/bin/bash*|/usr/bin/bash*|sh\ *|/bin/sh\ *|zsh*|-zsh*|/bin/zsh*) continue ;;
            *uvicorn*bioscholars*|*bioscholars.server.app*|*bioscholars.cli*|*/bin/bioscholars\ *) ;;
            *vite*|*esbuild*|*npm\ run\ *) ;;
            *) continue ;;
        esac
        in_project "$(cwd_of "$pid")" && roots="$roots $pid"
    done <<< "$table"

    # 逐层加入子进程（uvicorn 的工作进程、vite 的 esbuild 等）
    all=" $roots "
    added=1
    while [ -n "$added" ]; do
        added=""
        while read -r pid ppid cmd; do
            case "$all" in *" $pid "*) continue ;; esac
            case "$all" in *" $ppid "*) all="$all$pid "; added=1 ;; esac
        done <<< "$table"
    done
    for pid in $all; do echo "$pid"; done
}

show() {
    local pid
    for pid in $1; do
        ps -ww -o pid=,command= -p "$pid" 2>/dev/null | cut -c1-150
    done
}

# 仍然存活的进程号（忽略已退出、等待回收的）
alive() {
    local pid stat
    for pid in $1; do
        stat="$(ps -o stat= -p "$pid" 2>/dev/null)"
        case "$stat" in ""|Z*) ;; *) echo "$pid" ;; esac
    done
}

PIDS="$(find_pids)"

if [ "$1" = "--list" ]; then
    show "$PIDS"
    exit 0
fi

if [ -z "$PIDS" ]; then
    echo "没有正在运行的 BioScholar 进程"
else
    echo "正在关闭以下进程："
    show "$PIDS"
    kill $PIDS 2>/dev/null

    # 最多等 10 秒让其正常退出，仍未退出则强制结束
    for _ in $(seq 1 20); do
        LEFT="$(alive "$PIDS")"
        [ -z "$LEFT" ] && break
        sleep 0.5
    done
    if [ -n "$LEFT" ]; then
        echo "部分进程未响应，强制结束:" $LEFT
        kill -9 $LEFT 2>/dev/null
        sleep 1
    fi

    # 再扫描一遍，确认没有遗漏
    LEFT="$(alive "$PIDS $(find_pids)")"
    if [ -n "$LEFT" ]; then
        echo "错误: 以下进程无法关闭（可能属于其他用户，需要 sudo）：" >&2
        show "$LEFT" >&2
        exit 1
    fi
    echo "BioScholar 已全部关闭"
fi

# 端口仍被占用时说明是谁，但不关闭不属于本项目的程序
if command -v lsof >/dev/null; then
    for p in "${PORT:-25274}" 28922; do
        OTHER="$(lsof -nP -iTCP:"$p" -sTCP:LISTEN 2>/dev/null)"
        if [ -n "$OTHER" ]; then
            echo "提示: 端口 $p 正被其他程序占用（不属于本项目，未关闭）："
            echo "$OTHER"
        fi
    done
fi
exit 0
