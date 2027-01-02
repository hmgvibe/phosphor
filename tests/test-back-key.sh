#!/usr/bin/env bash
# 用假的 Moonlight 測電源鍵的逐層返回。需要 Linux（pgrep、pkill）。
set -euo pipefail
S=$(cd "$(dirname "$0")/.." && pwd)/overlay/usr/local/bin/surface-session
T=$(mktemp -d)
trap 'pkill -KILL -x moonlight 2>/dev/null || true; rm -rf "$T"' EXIT
export HOME=$T XDG_RUNTIME_DIR=$T XDG_CONFIG_HOME=$T/c XDG_STATE_HOME=$T/s MOONLIGHT=$T/moonlight PATH="$T:$PATH" T
mkdir -p "$T/c/surface-display"; echo pc > "$T/c/surface-display/host"

# 行為照 Moonlight 6.2.0：INT 在串流中只結束串流，否則關閉；命令列串流結束就關閉；TERM 一律關閉
cat > "$T/moonlight" <<'EOF'
#!/usr/bin/python3
import os, signal, sys, time
T = os.environ["T"]; cli = sys.argv[1:2] == ["stream"]; flag = T + "/gui-streaming"
def log(m): open(T + "/log", "a").write(m + "\n")
def on_int(*_):
    if not cli and os.path.exists(flag): os.remove(flag); log("gui-list")
    else: log("exit"); sys.exit(0)
def on_term(*_): log("term"); sys.exit(0)
signal.signal(signal.SIGINT, on_int); signal.signal(signal.SIGTERM, on_term)
log("start-cli " + sys.argv[5] if cli else "start-gui")
while True: time.sleep(.05)
EOF
printf '#!/bin/sh\ncase "$*" in *transform*) ;; *) echo front >> "$T/log" ;; esac\n' > "$T/swaymsg"   # 轉向不算回到主畫面
chmod +x "$T/moonlight" "$T/swaymsg"

SKIP=^$ # 要忽略的紀錄
log() { grep -vE "$SKIP" "$T/log" 2>/dev/null | paste -sd, || true; }
expect() { # 等紀錄變成預期內容
  for _ in $(seq 1 60); do
    got=$(log)
    [ "$got" = "$2" ] && { sleep .3; got=$(log); [ "$got" = "$2" ] && { echo "通過：$1"; return; }; }
    sleep .1
  done
  echo "失敗：$1"; echo "  預期 $2"; echo "  得到 $got"; exit 1
}
back() { bash "$S" back; }

: > "$T/log"; bash "$S" stream wifi & expect "按鈕開始串流" "start-cli 1824x1216"
back; expect "第一下回到 Moonlight" "start-cli 1824x1216,exit,start-gui"
back; expect "第二下回到主畫面" "start-cli 1824x1216,exit,start-gui,exit,front"
back; expect "主畫面再按不會出錯" "start-cli 1824x1216,exit,start-gui,exit,front,front"

: > "$T/log"; touch "$T/gui-streaming"; bash "$S" open & expect "從 Moonlight 開始串流" "start-gui"
back; expect "第一下回到清單" "start-gui,gui-list"
back; expect "第二下回到主畫面" "start-gui,gui-list,exit,front"

# 瀏覽器開著時電源鍵只關閉瀏覽器；它已經不在時不能擋住電源鍵
printf '#!/bin/sh\necho "browser $1" >> "$T/log"\n' > "$T/surface-browser"; chmod +x "$T/surface-browser"
sleep 60 & RUNPID=$!
mkdir "$T/run"; echo "$RUNPID" > "$T/run/surface-browser"
: > "$T/log"; XDG_RUNTIME_DIR=$T/run back; expect "瀏覽器開著時關閉瀏覽器" "browser close"
kill "$RUNPID"; wait "$RUNPID" 2>/dev/null || true
: > "$T/log"; XDG_RUNTIME_DIR=$T/run back; expect "瀏覽器已經不在時回到主畫面" "front"

# 終端機也一樣
printf '#!/bin/sh\necho "terminal $1" >> "$T/log"\n' > "$T/surface-terminal"; chmod +x "$T/surface-terminal"
sleep 60 & RUNPID=$!
echo "$RUNPID" > "$T/run/surface-terminal"
: > "$T/log"; XDG_RUNTIME_DIR=$T/run back; expect "終端機開著時關閉終端機" "terminal close"
kill "$RUNPID"; wait "$RUNPID" 2>/dev/null || true

# 熄屏時按電源鍵只是亮屏，不能順便返回；鎖著時不能關掉後面的瀏覽器
touch "$T/surface-woke"; : > "$T/log"; back; expect "剛亮屏的那一下不算返回" ""
touch -d '-5 seconds' "$T/surface-woke"; back; expect "亮屏一陣子後恢復正常" "front"
sleep 60 & RUNPID=$!
echo "$RUNPID" > "$T/run/surface-browser"; touch "$T/run/surface-locked"
: > "$T/log"; XDG_RUNTIME_DIR=$T/run back; expect "鎖著時不關閉瀏覽器" ""
rm "$T/run/surface-locked"; kill "$RUNPID"; wait "$RUNPID" 2>/dev/null || true

# 熄屏和亮屏：很多程式同時要求時只能做一次，熄屏做到一半就要亮屏也不能卡在全黑
printf '#!/bin/sh\ncase "$*" in *"set 0") sleep .3; echo off >> "$T/log" ;; *-r*) sleep .3; echo on >> "$T/log" ;; esac\n' > "$T/brightnessctl"; chmod +x "$T/brightnessctl"
light() { XDG_RUNTIME_DIR=$T/run bash "$(dirname "$S")/surface-brightness" "$1"; }
: > "$T/log"; light off & sleep .1
for _ in 1 2 3 4; do light on & done
wait; expect "同時亮屏只恢復一次" "off,on"
[ ! -e "$T/run/surface-screen-off" ] || { echo "失敗：亮屏後不能還留著熄屏的記號"; exit 1; }

[ -e "$T/surface-manual" ] || { echo "失敗：按電源鍵離開要留下記號"; exit 1; }
rm "$T/surface-manual"; : > "$T/log"; bash "$S" stream wifi & expect "再開始串流" "start-cli 1824x1216"
bash "$S" stop; SKIP=^front$; expect "程式收掉串流時不會打開 Moonlight" "start-cli 1824x1216,term"
[ ! -e "$T/surface-manual" ] || { echo "失敗：程式收掉的不能算使用者離開"; exit 1; }

# 換畫質時主畫面可能短暫到前面，先後不固定，所以不比對 front
SKIP=^front$
: > "$T/log"; bash "$S" stream wifi & expect "先開省頻寬" "start-cli 1824x1216"
bash "$S" stream full & expect "串流中換畫質" "start-cli 1824x1216,term,start-cli 2736x1824"
back; expect "換畫質後仍回到 Moonlight" "start-cli 1824x1216,term,start-cli 2736x1824,exit,start-gui"
back; expect "再回到主畫面" "start-cli 1824x1216,term,start-cli 2736x1824,exit,start-gui,exit"
