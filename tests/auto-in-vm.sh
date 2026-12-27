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
printf '#!/bin/sh\ncase "$*" in *max) echo 1000 ;; *"set 0") echo screen-off >> /var/tmp/fake/log ;; *-r*) echo screen-on >> /var/tmp/fake/log ;; esac\n' > $F/brightnessctl
cp /usr/local/bin/surface-ui $F/original; cp $F/original $F/surface-ui
chmod 755 $F/*; chmod 666 $F/log
mount --bind $F/AppRun /opt/moonlight/AppRun
mount --bind $F/brightnessctl /usr/bin/brightnessctl
mount --bind $F/surface-ui /usr/local/bin/surface-ui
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
l = importlib.machinery.SourceFileLoader("ui", "/usr/local/bin/surface-ui")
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
sed 's/BLANK_AFTER = 600/BLANK_AFTER = 15/' $F/original > $F/surface-ui   # 掛載的是同一個檔案，直接改內容
echo 127.0.0.1 > $C/host; chown -R display: /home/display/.config
host
pkill -x surface-ui
want connect "start stream" 40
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
tail -n 15 /home/display/.local/state/sway.log
dmesg | grep -iE "out of memory|oom-kill" | tail -n 5
echo AUTO-END
