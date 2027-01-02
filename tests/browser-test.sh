#!/usr/bin/env bash
# 在虛擬機裡測瀏覽器：從畫面上安裝真正的 Brave，用手指點輸入欄位讓懸浮鍵盤出現，輸入中文和英文，
# 左右滑動返回上一頁，播放 H.264 影片、調音量，再用電源鍵回到主畫面。接著插上隨身碟測「檔案」頁，最後測終端機。需要能連到 brave.com 和 github.com。
# 用法：sudo tests/browser-test.sh 映像檔 輸出資料夾
set -Eeuo pipefail
IMG=$(realpath "${1:?需要映像檔}")
OUT=${2:?需要輸出資料夾}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$OUT"
LOG=$OUT/browser.txt
W=$(mktemp -d /var/tmp/browser-test.XXXXXX)
QPID=''
WEB=''
cleanup() { for p in $QPID $WEB; do kill "$p" 2>/dev/null || true; done; rm -rf "$W"; }
trap cleanup EXIT
cp --sparse=always "$IMG" "$W/usb.img"
truncate -s 8G "$W/usb.img"

# 測試網頁：左上是按鈕，下面是輸入框；內容和影片狀態寫進標題，虛擬機裡從視窗名稱讀出來
mkdir "$W/web"
ffmpeg -v error -f lavfi -i testsrc2=size=640x360:rate=30 -t 20 -c:v libx264 -pix_fmt yuv420p -movflags +faststart "$W/web/t.mp4"
cat > "$W/web/t.html" <<'EOF'
<!doctype html><meta charset=utf-8><title>start</title>
<style>body{margin:0;background:#fff}button,video{position:absolute;top:0;height:200px;width:40%}video{right:0}textarea{position:absolute;top:210px;left:0;width:100%;height:600px;box-sizing:border-box;font-size:24px}</style>
<button onclick="n='BTN ';history.pushState({},'','#2');show()">button</button><video src=t.mp4 muted autoplay loop></video><textarea oninput="show()"></textarea>
<script>
let n='',v='';const t=document.querySelector('textarea'),m=document.querySelector('video');
const show=()=>document.title=`T[${n}${v}${t.value}]`;
m.ontimeupdate=()=>{if(m.currentTime>1&&m.videoWidth==640&&!v){v='VIDEO '+(MediaSource.isTypeSupported('video/webm; codecs="av01.0.08M.08"')?'AV1 ':'NOAV1 ')+(MediaSource.isTypeSupported('video/webm; codecs="vp9"')?'VP9 ':'')+'DPR'+devicePixelRatio+' ';show()}};
onpopstate=()=>{n='BACK ';show()};
</script>
EOF
# 隨身碟：一個 FAT32 分割區，裡面有中文檔名。虛擬機開著時才插上
truncate -s 64M "$W/stick.img"
echo 'start=2048, type=c' | sfdisk -q "$W/stick.img"
mkfs.vfat -F 32 -n PHOTOS --offset 2048 "$W/stick.img" 64512 > /dev/null
mkdir "$W/mnt"; mount -o loop,offset=1048576,utf8 "$W/stick.img" "$W/mnt"
echo hello > "$W/mnt/照片說明.txt"; umount "$W/mnt"

python3 -m http.server --bind 127.0.0.1 --directory "$W/web" 18090 > /dev/null 2>&1 &
WEB=$!

cat > "$W/run.sh" <<'EOF'
sleep 20
R=/run/user/$(id -u display)
as() { runuser -u display -- env HOME=/home/display XDG_RUNTIME_DIR="$R" DBUS_SESSION_BUS_ADDRESS="unix:path=$R/bus" WAYLAND_DISPLAY=wayland-1 \
  SWAYSOCK="$(ls "$R"/sway-ipc.*.sock | head -1)" "$@"; }
tree() { as swaymsg -r -t get_tree; }
until_ok() { # 名稱、最多秒數、指令
  local name=$1 left=$2; shift 2
  while [ "$left" -gt 0 ]; do if "$@" > /dev/null 2>&1; then echo "$name=ok"; return; fi; sleep 1; left=$((left - 1)); done
  echo "$name=fail"
}
title() { tree | grep -qF "$1"; }
open_window() { tree | grep -qiE '"app_id": "brave'; }
no_window() { ! open_window && ! pgrep -u display -x brave; }
APP=/home/display/.local/share/phosphor/brave
echo "mem_before=$(free -m | awk '/^Mem/{print $3}')"
[ -e "$APP" ] && echo preinstalled=yes || echo preinstalled=no
echo READY
until_ok install 240 test -x $APP/brave
echo "Version=$(cat $APP/phosphor-version)"; [ -u $APP/chrome-sandbox ] && echo setuid=fail || echo setuid=ok; echo "app_mb=$(du -sm $APP | cut -f1) free_mb=$(df -BM --output=avail / | tail -1 | tr -dc 0-9)"
echo INSTALLED
until_ok window 60 open_window; tree | grep -iE '"app_id": "brave|"class": "brave' | sort -u
until_ok keyboard_running 10 pgrep -u display -f surface-keyboard
until_ok update 20 test -s /home/display/.cache/phosphor-brave/checked
sleep 8; echo START-PAGE
until_ok back_key 30 no_window
until_ok keyboard_ended 10 sh -c '! pgrep -u display -f surface-keyboard'
tree | grep -o '"focused": true' | head -1
# 假的觸控螢幕：從第二個序列埠讀座標。兩個數字是點一下，四個是從一處滑到另一處
cat > /var/tmp/touch.py <<'PY'
import fcntl, struct, time
SYN, KEY, ABS = 0, 1, 3
ui = open("/dev/uinput", "wb", buffering=0)
for request, value in ((0x40045564, KEY), (0x40045564, ABS), (0x40045565, 0x14a), (0x4004556e, 1)):   # 種類、BTN_TOUCH、直接觸控
    fcntl.ioctl(ui, request, value)
for code, top, res in ((0, 2735, 10), (1, 1823, 10), (0x2f, 9, 0), (0x35, 2735, 10), (0x36, 1823, 10), (0x39, 65535, 0)):
    fcntl.ioctl(ui, 0x40045567, code)
    fcntl.ioctl(ui, 0x401c5504, struct.pack("HHiiiiii", code, 0, 0, 0, top, 0, 0, res))
fcntl.ioctl(ui, 0x405c5503, struct.pack("HHHH80sI", 3, 1, 1, 1, b"Test touchscreen", 0))
fcntl.ioctl(ui, 0x5501)
def send(*events):
    ui.write(b"".join(struct.pack("llHHi", 0, 0, *e) for e in (*events, (SYN, 0, 0))))
track = 0
print("ready", flush=True)
for line in open("/dev/ttyS1"):
    x, y, *end = map(int, line.split())
    track += 1
    send((ABS, 0x2f, 0), (ABS, 0x39, track), (ABS, 0x35, x), (ABS, 0x36, y), (KEY, 0x14a, 1), (ABS, 0, x), (ABS, 1, y))
    time.sleep(.07)
    for i in range(1, 31) if end else ():
        px, py = x + (end[0] - x) * i // 30, y + (end[1] - y) * i // 30
        send((ABS, 0x35, px), (ABS, 0x36, py), (ABS, 0, px), (ABS, 1, py))
        time.sleep(.016)
    send((ABS, 0x39, -1), (KEY, 0x14a, 0))
PY
# 設定把觸控綁在 Surface 的內建螢幕 eDP-1；虛擬機沒有這個螢幕，所以改綁虛擬機的螢幕。要綁定，轉向時觸控才會跟著轉
as swaymsg -q "input type:touch map_to_output $(as swaymsg -r -t get_outputs | python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["name"])')"
stty -F /dev/ttyS1 raw -echo; python3 /var/tmp/touch.py > /var/tmp/touch.log 2>&1 &
sleep 3; cat /var/tmp/touch.log; as swaymsg -r -t get_inputs | grep -E '"(identifier|type)"' | paste - - | grep -i touch
# 第二次：測試網頁
as surface-browser open http://10.0.2.2:18090/t.html > /var/tmp/open.log 2>&1 &
until_ok page 60 title 'T['
until_ok video 30 title 'VIDEO'
until_ok no_av1 5 title 'NOAV1 VP9'
until_ok scale 5 title 'DPR2 '
echo "width=$(tree | python3 -c '
import json, sys
def walk(n):
    yield n
    for k in n.get("nodes", []) + n.get("floating_nodes", []): yield from walk(k)
print([(n["rect"]["width"], n["rect"]["height"]) for n in walk(json.load(sys.stdin)) if "brave" in str(n.get("app_id")).lower()])')"
echo TEST-PAGE
until_ok chinese 40 title '你好'
echo CHINESE
until_ok english 40 title '你好aB]'
until_ok outside 30 title 'BTN '
until_ok swipe 30 title 'BACK '
echo "title: $(tree | grep -F 'T[' | head -1)"
as wpctl status | sed -n '/Audio/,/Video/p' | head -20
v() { as wpctl get-volume @DEFAULT_AUDIO_SINK@ | awk '{print $2 * 100}'; }
as wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.40; as surface-volume up; [ "$(v)" = 45 ] && [ "$(cat "$R/surface-volume")" = 45 ] && echo volume=ok || echo "volume=fail $(v)"
as wpctl inspect @DEFAULT_AUDIO_SINK@ | grep -E 'node.name|media.class|alsa.card_name'
as surface-check | grep 喇叭
echo "mem_open=$(free -m | awk '/^Mem/{print $3}')"
as surface-browser close; until_ok close 30 no_window
until_ok last 10 grep -q '"hot"' "$R/surface-browser-last"; cat "$R/surface-browser-last"; echo
[ -e "$R/surface-browser" ] && echo pid_file=fail || echo pid_file=ok
[ "$(stat -c %U /home/display/.config/surface-display/rime)" = display ] && echo rime_user=ok
# 簡體、翻頁和詞庫載入時間
as python3 - <<'PY'
import importlib.machinery, importlib.util, os, time
l = importlib.machinery.SourceFileLoader("kb", "/usr/local/bin/surface-keyboard")
kb = importlib.util.module_from_spec(importlib.util.spec_from_loader("kb", l)); l.exec_module(kb)
os.makedirs("/tmp/rime", exist_ok=True); began = time.monotonic()
p = kb.Pinyin(user="/tmp/rime"); print("rime_seconds=%.1f" % (time.monotonic() - began))
def word(text):
    for c in text: p.press(c)
    return p.press("space")[1]
trad = word("hanzi"); p.simplified(True); simp = word("hanzi")
print("traditional=%s simplified=%s" % (trad, simp)); print("script=%s" % ("ok" if (trad, simp) == ("漢字", "汉字") else "fail"))
for c in "shi": p.press(c)
first = p.words[:]; p.turn(False); print("paging=%s %s" % ("ok" if p.words != first and p.page == 1 and len(first) == 8 else "fail", first)); p.clear(); p.close()
PY
as surface-browser remove; [ -e $APP ] || [ -e /home/display/.config/phosphor-brave ] && echo remove=fail || echo remove=ok
# 檔案頁：插上隨身碟、新增資料夾（用懸浮鍵盤命名）、複製、安全退出
K=/run/media/surface/PHOTOS
echo FILES
until_ok usb_mount 40 mountpoint -q $K
grep " $K " /proc/mounts; ls -la $K
grep " $K " /proc/mounts | grep -q noexec && [ -e "$K/照片說明.txt" ] && echo usb_name=ok || echo usb_name=fail
echo STICK
until_ok folder 60 test -d $K/ab
until_ok name_keyboard_ended 10 sh -c '! pgrep -u display -f surface-keyboard'
as python3 - <<'PY'
import os, sys
sys.path.insert(0, "/usr/local/share/surface"); sys.dont_write_bytecode = True
import files
usb, home = files.MEDIA + "/PHOTOS", "/home/display/Downloads"
print("places=%s" % files.places("/home/display"))
os.makedirs(usb + "/ab", exist_ok=True)
files.Transfer([usb + "/照片說明.txt"], home, False).run()
files.rename(home + "/照片說明.txt", "新名稱.txt")
files.Transfer([home + "/新名稱.txt"], usb + "/ab", True).run()
print("transfer=%s" % ("ok" if open(usb + "/ab/新名稱.txt").read() == "hello\n" and not files.listing(home) else "fail"))
PY
echo COPIED
until_ok eject 40 test ! -e $K
until_ok unplugged 10 sh -c '! lsblk -no LABEL | grep -q PHOTOS'
echo EJECTED
# 終端機：用懸浮鍵盤輸入指令；電源鍵只收起畫面，再打開會接回原本的工作
terminal() { tree | grep -q '"app_id": "foot"'; }
no_terminal() { ! terminal; }
until_ok terminal 60 terminal
until_ok terminal_keyboard 10 pgrep -u display -f 'surface-keyboard terminal'
sleep 3; echo TERMINAL
until_ok terminal_typed 40 test -e /home/display/Downloads/xy
echo "terminal_size=$(tree | python3 -c '
import json, sys
def walk(n):
    yield n
    for k in n.get("nodes", []) + n.get("floating_nodes", []): yield from walk(k)
print([(n["rect"]["width"], n["rect"]["height"]) for n in walk(json.load(sys.stdin)) if n.get("app_id") == "foot"])')"
echo TYPED
until_ok terminal_back 30 no_terminal
until_ok terminal_keyboard_ended 10 sh -c '! pgrep -u display -f surface-keyboard'
echo "--- terminal.log"; tail -n 15 /home/display/.local/state/terminal.log; ls -la /home/display/Downloads; as tmux ls; pgrep -u display -af 'foot|tmux|surface-'
as surface-session terminal > /var/tmp/terminal.log 2>&1 &
until_ok terminal_again 20 terminal; sleep 2
as tmux capture-pane -p -t main | grep -q 'touch xy' && echo terminal_kept=ok || echo terminal_kept=fail
as tmux send-keys -t main exit Enter; until_ok terminal_exit 20 no_terminal
until_ok terminal_pid 10 test ! -e "$R/surface-terminal"   # 視窗消失後，還要等鍵盤收掉才會刪除
# 螢幕方向：在菜單按「直放」，再用直放的座標按「橫放」，確認觸控也跟著轉
turned() { as swaymsg -r -t get_outputs | grep -q "\"transform\": \"$1\""; }
echo ROTATE
until_ok rotate_tall 40 turned 90; sleep 3; echo TALL
until_ok rotate_back 40 turned normal; sleep 2; echo ROTATED
cat /var/tmp/terminal.log /home/display/.local/state/terminal.log | tail -8; journalctl -q --no-pager -u 'surface-usb-*' | tail -8
echo "--- browser.log"; tail -n 15 /home/display/.local/state/browser.log; cat /var/tmp/open.log
echo "--- sway.log"; tail -n 12 /home/display/.local/state/sway.log
echo "--- user services"; as systemctl --user --failed --no-legend --plain
dmesg | grep -iE 'out of memory|oom-kill' | tail -3
echo BROWSER-END
EOF

b64=$(base64 -w0 "$W/run.sh")
unit=$(printf '[Unit]\nAfter=multi-user.target\n[Service]\nType=oneshot\nTimeoutStartSec=infinity\nStandardOutput=file:/dev/ttyS0\nStandardError=file:/dev/ttyS0\nExecStart=/bin/sh -c "echo %s | base64 -d | bash"\n' "$b64" | base64 -w0)
drop=$(printf '[Unit]\nWants=check.service\n' | base64 -w0)
early=$(printf '[Unit]\nDefaultDependencies=no\nBefore=basic.target\n[Service]\nType=oneshot\nExecStart=/bin/sh -c "echo export LP_NUM_THREADS=0 > /run/surface-test.env"\n' | base64 -w0)
edrop=$(printf '[Unit]\nWants=testenv.service\n' | base64 -w0)
cp /usr/share/OVMF/OVMF_VARS_4M.fd "$W/vars.fd"
accel=tcg; if [ -w /dev/kvm ]; then accel=kvm; fi
qemu-system-x86_64 -machine q35,accel=$accel -cpu max -smp 4 -m 4096 -display none \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file="$W/vars.fd" \
  -device qemu-xhci -drive if=none,id=usb,format=raw,file="$W/usb.img" -device usb-storage,drive=usb,bootindex=1 \
  -drive if=none,id=stick,format=raw,file="$W/stick.img" \
  -device usb-tablet -audiodev none,id=snd -device ich9-intel-hda -device hda-output,audiodev=snd \
  -vga none -device virtio-vga,edid=on,xres=2736,yres=1824 -nic user -serial file:"$LOG" -serial unix:"$W/touch",server,nowait \
  -monitor unix:"$W/mon",server,nowait -qmp unix:"$W/qmp",server,nowait \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.check.service=$unit" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.multi-user.target=$drop" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.testenv.service=$early" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.basic.target=$edrop" &
QPID=$!
timeout 600 python3 "$HERE/drive-browser.py" "$W/mon" "$W/qmp" "$LOG" "$W" || echo "操作沒有走完"
kill "$QPID" 2>/dev/null || true; wait "$QPID" 2>/dev/null || true
QPID=''
for f in "$W"/*.ppm; do [ ! -s "$f" ] || pnmtopng "$f" > "$OUT/browser-$(basename "$f" .ppm).png"; done
tr -d '\r' < "$LOG" | sed -n '/^mem_before/,$p'
bad=0
check() { grep -qE "^$1" <(tr -d '\r' < "$LOG") || { echo "沒有通過：$1" >&2; bad=1; }; }
check 'preinstalled=no'
for t in install setuid update window keyboard_running back_key keyboard_ended page video no_av1 scale last chinese english outside swipe volume close pid_file rime_user script paging remove \
  usb_mount usb_name folder name_keyboard_ended transfer eject unplugged terminal terminal_keyboard terminal_typed terminal_back \
  terminal_keyboard_ended terminal_again terminal_kept terminal_exit terminal_pid rotate_tall rotate_back; do
  check "$t=ok"
done
check '\[通過\] 找到喇叭'
check 'width=\[\(2736, 1824\)\]'   # 填滿螢幕，沒有多出標題列
check 'terminal_size=\[\(2736, (9|10|11)[0-9]+\)\]'   # 懸浮鍵盤在下方時，終端機要讓出位置
check 'BROWSER-END'
exit $bad
