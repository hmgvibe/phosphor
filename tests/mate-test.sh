#!/usr/bin/env bash
# 在虛擬機裡測陪伴模式：真正的 GTK 走過每一頁（橫放和直放），再由外面的假主電腦配對、連線，用手指操作。
# 用法：sudo tests/mate-test.sh 映像檔 輸出資料夾
set -Eeuo pipefail
IMG=$(realpath "${1:?需要映像檔}")
OUT=${2:?需要輸出資料夾}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$OUT"
LOG=$OUT/mate.txt
W=$(mktemp -d /var/tmp/mate-test.XXXXXX)
QPID=''
cleanup() { [ -z "$QPID" ] || kill "$QPID" 2>/dev/null || true; rm -rf "$W"; }
trap cleanup EXIT
cp --sparse=always "$IMG" "$W/usb.img"
truncate -s 8G "$W/usb.img"
# 測試程式太長，放不進開機參數，所以做成一個沒有檔案系統的隨身碟，裡面直接是 tar
tar -C "$HERE" -cf "$W/files.tar" mate-in-vm.py fakeapp.py touch.py
truncate -s %1M "$W/files.tar"

cat > "$W/run.sh" <<'EOF'
sleep 15
D=/var/tmp/mate; mkdir -p $D; tar -xf /dev/disk/by-id/usb-*MATEFILES* -C $D
: > $D/finger; : > $D/log; chown -R display: $D; chmod 755 $D/mate-in-vm.py
R=/run/user/$(id -u display)
as() { runuser -u display -- env HOME=/home/display XDG_RUNTIME_DIR="$R" WAYLAND_DISPLAY=wayland-1 SWAYSOCK="$(ls "$R"/sway-ipc.*.sock | head -1)" "$@"; }
as swaymsg -q "input type:touch map_to_output $(as swaymsg -r -t get_outputs | python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["name"])')"
tail -n 0 -f $D/finger | python3 $D/touch.py /dev/stdin > /var/tmp/touch.log 2>&1 &
printf '#!/bin/sh\nexec python3 %s/mate-in-vm.py > %s/log 2>&1\n' $D $D > $D/ui; chmod 755 $D/ui
echo; echo MATE-BEGIN
mount --bind $D/ui /usr/local/bin/surface-ui
pkill -x surface-ui
tail -n +1 -f $D/log & T=$!
i=0; while ! grep -q MATE-END $D/log && [ $i -lt 400 ]; do sleep 1; i=$((i + 1)); done
sleep 1; kill $T
echo "--- sway.log"; tail -n 8 /home/display/.local/state/sway.log
dmesg | grep -iE 'out of memory|oom-kill' | tail -3
echo MATE-DONE
EOF
unit=$(printf '[Unit]\nAfter=multi-user.target\n[Service]\nType=oneshot\nTimeoutStartSec=infinity\nStandardOutput=file:/dev/ttyS0\nStandardError=file:/dev/ttyS0\nExecStart=/bin/sh -c "echo %s | base64 -d | bash"\n' "$(base64 -w0 "$W/run.sh")" | base64 -w0)
drop=$(printf '[Unit]\nWants=check.service\n' | base64 -w0)
early=$(printf '[Unit]\nDefaultDependencies=no\nBefore=basic.target\n[Service]\nType=oneshot\nExecStart=/bin/sh -c "echo export LP_NUM_THREADS=0 > /run/surface-test.env"\n' | base64 -w0)
edrop=$(printf '[Unit]\nWants=testenv.service\n' | base64 -w0)
cp /usr/share/OVMF/OVMF_VARS_4M.fd "$W/vars.fd"
accel=tcg; if [ -w /dev/kvm ]; then accel=kvm; fi
qemu-system-x86_64 -machine q35,accel=$accel -cpu max -smp 4 -m 4096 -display none \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file="$W/vars.fd" \
  -device qemu-xhci -drive if=none,id=usb,format=raw,file="$W/usb.img" -device usb-storage,drive=usb,bootindex=1 \
  -drive if=none,id=files,format=raw,readonly=on,file="$W/files.tar" -device usb-storage,drive=files,serial=MATEFILES \
  -vga none -device virtio-vga,edid=on,xres=2736,yres=1824 -nic user,hostfwd=tcp:127.0.0.1:18560-:8560 -serial file:"$LOG" \
  -monitor unix:"$W/mon",server,nowait \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.check.service=$unit" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.multi-user.target=$drop" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.testenv.service=$early" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.basic.target=$edrop" &
QPID=$!
bad=0
timeout 480 python3 "$HERE/drive-mate.py" "$W/mon" "$LOG" "$W" 18560 > "$W/pc.txt" 2>&1 || bad=1
cat "$W/pc.txt"
kill "$QPID" 2>/dev/null || true; wait "$QPID" 2>/dev/null || true
QPID=''
for f in "$W"/*.ppm; do
  [ -s "$f" ] || continue
  n=$(basename "$f" .ppm)
  # 直放時螢幕順時針轉了 90 度，轉回來才是看到的樣子；縮成一半就夠看
  case $n in tall-*) pnmflip -rotate90 "$f" ;; *) cat "$f" ;; esac | pamscale .5 | pnmtopng > "$OUT/mate-$n.png" || true
done
tr -d '\r' < "$LOG" | sed -n '/MATE-BEGIN/,/MATE-DONE/p'
text() { tr -d '\r' < "$LOG" | sed -n '/MATE-BEGIN/,$p'; }
check() { grep -qE "^$1" <(text) || { echo "沒有通過：$1" >&2; bad=1; }; }
if text | grep -E '^page_.*=fail|CRITICAL|Gtk-WARNING|Theme pars|Traceback|^stopped='; then echo '沒有通過：上面這些頁面或警告' >&2; bad=1; fi
[ "$(text | grep -c '^page_.*=ok')" -ge 42 ] || { echo '沒有通過：有頁面沒走到' >&2; bad=1; }
check 'font=.*SourceSans3.*Light'
check 'font_default=.*NotoSansCJK'      # 其他頁面的英數字不能換掉
for t in swipe_up swipe_down swipe_card typing add typing_done swipe_page note_typing entry paired link turn tap leave; do check "$t=ok"; done
code=$(sed -n 's/^PC: code //p' "$W/pc.txt" | head -1)
[ -n "$code" ] && check "code=$code" || { echo '沒有通過：配對的數字' >&2; bad=1; }
for t in '"do": "seek"' '"do": "play"'; do grep -qF "$t" "$W/pc.txt" || { echo "主電腦沒有收到 $t" >&2; bad=1; }; done
# 大時鐘：筆畫左緣在 x = 112，底部和卡片的下緣（1520）對齊
python3 - "$W/wide-00.ppm" <<'EOF' || bad=1
import sys
with open(sys.argv[1], "rb") as f:
    f.readline(); w, h = map(int, f.readline().split()); f.readline(); d = f.read()
lit = [(y, i) for y in range(900, 1560, 2) for i, v in enumerate(d[3 * (w * y + 40) + 1:3 * (w * y + 1500):3]) if v > 0xa0]
left, low = min(i for _, i in lit) + 40, max(y for y, _ in lit)
print(f"大時鐘：左緣 {left}，底部 {low}")
sys.exit(abs(left - 112) > 5 or abs(low - 1520) > 14)
EOF
exit $bad
