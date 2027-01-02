#!/bin/sh
# 在虛擬機裡測自動連線、斷線重連、熄屏和喚醒。由 boot-test.sh 帶進去，在截圖之後執行，不會放進映像。
# 用假的主電腦（本機 47989 埠）、假的 Moonlight 和假的亮度工具；熄屏時間縮短成 15 秒。
F=/var/tmp/fake; mkdir -p $F; chmod 777 $F; : > $F/log; chmod 666 $F/log
cat > $F/moonlight <<'EOF'
#!/usr/bin/python3
import os, sys, time
log = lambda m: open("/var/tmp/fake/log", "a").write(m + "\n")
log("start " + sys.argv[1]); print("Received first video packet after 9 ms", flush=True)
while not os.path.exists("/var/tmp/fake/cut"): time.sleep(.2)
print("Connection terminated: -1", flush=True); log("error-dialog")
time.sleep(999)
EOF
printf '#!/bin/sh\nexec /var/tmp/fake/moonlight "$@"\n' > $F/AppRun
printf '#!/bin/sh\ncase "$*" in *max) echo 1000 ;; *get) echo 500 ;; *"set 0") echo screen-off >> /var/tmp/fake/log ;; *-r*) echo screen-on >> /var/tmp/fake/log ;; esac\n' > $F/brightnessctl
cp /usr/local/share/surface/phosphor/core.py $F/original; cp $F/original $F/core.py
chmod 755 $F/*; chmod 666 $F/log
mount --bind $F/AppRun /opt/moonlight/AppRun
mount --bind $F/brightnessctl /usr/bin/brightnessctl
mount --bind $F/core.py /usr/local/share/surface/phosphor/core.py
host() { python3 -c '
import socket
s = socket.create_server(("127.0.0.1", 47989))
while True: s.accept()[0].close()' & H=$!; }
want() { # 名稱、預期紀錄、最多秒數
  i=0; while [ $i -lt "$3" ]; do
    [ "$(paste -sd, $F/log)" = "$2" ] && { echo "auto_$1=ok"; return; }
    sleep 1; i=$((i + 1))
  done
  echo "auto_$1=fail 得到 $(paste -sd, $F/log)"
}
echo; echo AUTO-BEGIN
C=/home/display/.config/surface-display; mkdir -p $C
# 還沒設定主電腦：假的 Apollo 在網路上廣播自己，主畫面要自動列出來，按 Enter 就開始配對
rm -f $C/host; chown -R display: /home/display/.config
python3 - <<'EOF' &
import importlib.machinery, importlib.util, socket, struct, threading
l = importlib.machinery.SourceFileLoader("ui", "/usr/local/share/surface/phosphor/core.py")
ui = importlib.util.module_from_spec(importlib.util.spec_from_loader("ui", l)); l.exec_module(ui)
name = lambda n: b"".join(bytes([len(p)]) + p for p in n.encode().split(b".")) + b"\0"
rec = lambda owner, kind, data: name(owner) + struct.pack(">HHIH", kind, 1, 60, len(data)) + data
m = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
m.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); m.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
m.bind(("", 5353)); m.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton("224.0.0.251") + bytes(4))
def answer():
    while True:
        q, peer = m.recvfrom(9000)
        if q[2] & 0x80 or b"_nvstream" not in q: continue
        s = "vm-test." + ui.NVSTREAM
        m.sendto(q[:2] + struct.pack(">5H", 0x8400, 0, 2, 0, 0) + rec(ui.NVSTREAM, 12, name(s)) +
                 rec(s, 33, struct.pack(">3H", 0, 0, 47989) + name("vm-test.local")), peer)
threading.Thread(target=answer, daemon=True).start()
w = socket.create_server(("", 47989))
while True:
    c = w.accept()[0]; c.recv(4096)
    c.sendall(b"HTTP/1.0 200 OK\r\n\r\n<root><hostname>VM-Test</hostname><uniqueid>1</uniqueid></root>"); c.close()
EOF
A=$!
pkill -x surface-ui; sleep 12
echo AUTO-ENTER   # boot-test.sh 看到就截圖並按 Enter
want find "start pair" 15
[ "$(cat $C/host 2>/dev/null)" = VM-Test ] && echo auto_find_name=ok || echo "auto_find_name=fail 得到 $(cat $C/host 2>/dev/null)"
kill $A; pkill -x moonlight; sleep 2; : > $F/log
sed 's/BLANK_AFTER = 600/BLANK_AFTER = 15/; s|^POWER = .*|POWER = "/var/tmp/fake/power"|' $F/original > $F/core.py   # 掛載的是同一個檔案，直接改內容
echo 127.0.0.1 > $C/host; chown -R display: /home/display/.config
host
pkill -x surface-ui
want connect "start stream" 40
# 串流中：電量不足和調亮度都要疊在最上面顯示；接上電源就收起來
as() { runuser -u display -- env HOME=/home/display XDG_RUNTIME_DIR="/run/user/$(id -u display)" WAYLAND_DISPLAY=wayland-1 "$@"; }
toast() { # 名稱、區域、提示的底色、要不要看到、最多秒數
  i=0; while [ $i -lt "$5" ]; do
    n=$(as grim -t ppm -g "$2" - | python3 -c 'import sys; d = sys.stdin.buffer.read(); c = bytes.fromhex(sys.argv[1]); print(sum(d[i:i + 3] == c for i in range(len(d) % 3, len(d), 3)))' "$3")
    if [ "$4" = yes ] && [ "$n" -gt 9000 ]; then echo "toast_$1=ok"; return; fi
    if [ "$4" = no ] && [ "$n" -lt 100 ]; then echo "toast_$1=ok"; return; fi
    sleep 1; i=$((i + 1))
  done
  echo "toast_$1=fail 相符的點 $n"
}
mkdir -p $F/power/BAT1; echo Discharging > $F/power/BAT1/status; echo 9 > $F/power/BAT1/capacity
toast battery "968,56 800x120" 8c2f39 yes 30
echo TOAST-SHOT; sleep 5   # boot-test.sh 看到就截圖
echo Charging > $F/power/BAT1/status
toast charging "968,56 800x120" 8c2f39 no 30
(for i in 1 2 3 4 5 6 7 8; do as surface-brightness up; sleep .7; done) & B=$!   # 只顯示 1.5 秒，連按讓它留著
toast brightness "868,1640 1000x130" 1d242c yes 5
wait $B
[ "$(cat $C/brightness)" = "500 1000" ] && echo brightness_saved=ok || echo "brightness_saved=fail 得到 $(cat $C/brightness)"
toast brightness_gone "868,1640 1000x130" 1d242c no 8
kill $H; touch $F/cut
want offline "start stream,error-dialog" 10
i=0; while pgrep -x moonlight >/dev/null && [ $i -lt 20 ]; do sleep 1; i=$((i + 1)); done
pgrep -x moonlight >/dev/null && echo "auto_close=fail" || echo "auto_close=ok"
want blank "start stream,error-dialog,screen-off" 50
echo AUTO-KEY   # boot-test.sh 看到就按一個鍵
want wake "start stream,error-dialog,screen-off,screen-on" 20
want blank2 "start stream,error-dialog,screen-off,screen-on,screen-off" 50
rm -f $F/cut; host
want resume "start stream,error-dialog,screen-off,screen-on,screen-off,screen-on,start stream" 30
# 打開真正的 Moonlight，確認介面有放大；boot-test.sh 看到 MOONLIGHT-SHOT 就截圖
echo off > $C/auto; kill $H; pkill -KILL -x moonlight; sleep 3
SOCK=$(ls /run/user/"$(id -u display)"/sway-ipc.*.sock | head -1)
# 直放：整個畫面都轉，主畫面換成直放的版面；boot-test.sh 看到 PORTRAIT-SHOT 就截圖。串流中和串流後都不能自己轉回來
turned() { # 名稱、預期方向
  i=0; while [ $i -lt 15 ]; do
    t=$(as env SWAYSOCK="$SOCK" swaymsg -r -t get_outputs | python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["transform"])')
    [ "$t" = "$2" ] && { echo "$1=ok"; return; }
    sleep 1; i=$((i + 1))
  done
  echo "$1=fail 得到 $t"
}
echo 90 > $C/portrait
as env SWAYSOCK="$SOCK" surface-rotate
turned portrait_on 90
sleep 3; echo PORTRAIT-SHOT; sleep 5
as env SWAYSOCK="$SOCK" surface-session stream wifi > /dev/null 2>&1 &
sleep 4; as env SWAYSOCK="$SOCK" surface-session stop
turned portrait_kept 90
rm -f $C/portrait; as env SWAYSOCK="$SOCK" surface-rotate
turned portrait_off normal
# 主畫面按電源鍵熄屏，再按一下亮屏；熄屏時間改回 10 分鐘，才知道是電源鍵造成的。boot-test.sh 看到 AUTO-POWER 就按電源鍵
as surface-brightness on
sed 's|^POWER = .*|POWER = "/var/tmp/fake/power"|' $F/original > $F/core.py
pkill -x surface-ui; sleep 12; : > $F/log
echo AUTO-POWER1
want power_off "screen-off" 15
sleep 6; want power_stays "screen-off" 1   # 放開按鍵後不能自己亮回來
echo AUTO-POWER2
want power_on "screen-off,screen-on" 15
sleep 4; want power_stays_on "screen-off,screen-on" 1
umount /opt/moonlight/AppRun
as env SWAYSOCK="$SOCK" DISPLAY=:0 surface-session open > /dev/null 2>&1 &
i=0; while [ $i -lt 40 ]; do
  as env SWAYSOCK="$SOCK" swaymsg -r -t get_tree | grep -qi '"class": "[^"]*moonlight' && break
  sleep 1; i=$((i + 1))
done
[ $i -lt 40 ] && echo moonlight_window=ok || { echo moonlight_window=fail; tail -n 25 /home/display/.local/state/moonlight.log; }
echo "moonlight_scale=$(tr '\0' '\n' < "/proc/$(pgrep -x moonlight | head -1)/environ" | sed -n 's/^QT_SCALE_FACTOR=//p')"
sleep 8; echo MOONLIGHT-SHOT; sleep 6
tail -n 15 /home/display/.local/state/sway.log
dmesg | grep -iE "out of memory|oom-kill" | tail -n 5
echo AUTO-END
# 最後測低電量自動關機；先等 boot-test.sh 從外面測完鏡頭
sleep 40
echo 3 > $F/power/BAT1/capacity; echo Discharging > $F/power/BAT1/status
echo BATTERY-LOW; sleep 300
