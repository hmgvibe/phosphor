#!/bin/sh
# 在虛擬機裡執行，結果輸出到序列埠。由 boot-test.sh 帶進去，不會放進映像。
echo; echo SMOKE-BEGIN
echo "kernel=$(uname -r)"
echo "nvme_ro=$(cat /sys/block/nvme0n1/ro)"
echo "root_mb=$(df -BM --output=size / | tail -1 | tr -dc 0-9)"
for p in sway surface-ui swayidle; do
  if pgrep -u display -f "$p" >/dev/null; then echo "$p=up"; else echo "$p=down"; fi
done
if pgrep -x plymouthd >/dev/null; then echo splash_ended=no; else echo splash_ended=ok; fi
echo "splash_played=$(cat /run/phosphor-splash)"
systemctl show -p ActiveState,ExecMainStatus phosphor-handover plymouth-quit | tr '\n' ' '; echo
echo "mem_mb=$(free -m | awk '/^Mem/{print $3}')"
for s in NetworkManager nftables; do echo "$s=$(systemctl is-active $s)"; done
XDG_RUNTIME_DIR=/run/user/$(id -u display)
if [ -e "$XDG_RUNTIME_DIR/surface-idle" ]; then echo idle=1; else echo idle=0; fi
SWAYSOCK=$(ls "$XDG_RUNTIME_DIR"/sway-ipc.*.sock | head -1)
WAYLAND_DISPLAY=wayland-1
export XDG_RUNTIME_DIR SWAYSOCK WAYLAND_DISPLAY
echo "--- windows"
swaymsg -r -t get_tree | grep -E 'app_id|fullscreen_mode' | tr -d ' \n'; echo
echo "--- sway check"
sway -C -c /etc/sway/surface.conf 2>&1 | grep -iE 'error|invalid' | head
echo GRIM-BEGIN; grim -l 9 - | base64 -w 200; echo GRIM-END
# 還原設定
C=/home/display/.config
if nmcli -t -f NAME connection show | grep -qx restore-test; then echo restore_wifi=ok; else echo restore_wifi=bad; fi
if [ "$(cat $C/surface-display/quality)" = wifi ] && grep -q restored=1 "$C/Moonlight Game Streaming Project/Moonlight.conf" &&
  [ "$(stat -c %U:%a "$C/Moonlight Game Streaming Project/Moonlight.conf")" = display:600 ]; then echo restore_files=ok; else echo restore_files=bad; ls -lR $C; fi
if mountpoint -q /boot/efi && [ ! -e /boot/efi/settings.tar ]; then echo restore_cleaned=ok; else echo restore_cleaned=bad; fi
journalctl -b -u surface-restore-settings.service --no-pager | tail -5
# 虛擬機沒有鏡頭，但可以確認驅動和這個核心相容、使用者有權限啟動，而且影像能走到畫面格式
runuser -u display -- systemctl --no-ask-password start surface-camera.service && echo camera_service=ok
echo "camera_modules=$(lsmod | grep -cE '^(intel_ipu6|intel_ipu6_isys|ov5693|ov8865|dw9719) ')"
modinfo -n intel-ipu6
runuser -u display -- python3 - <<'EOF'
import faulthandler, importlib.machinery, importlib.util, time, gi
faulthandler.dump_traceback_later(60, exit=True)   # 卡住就印出停在哪裡，後面的測試才不會錯開
gi.require_version("Gst", "1.0"); gi.require_version("Gdk", "4.0"); gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Graphene, Gsk, Gst, Gtk
loader = importlib.machinery.SourceFileLoader("ui", "/usr/local/share/surface/phosphor/core.py")
ui = importlib.util.module_from_spec(importlib.util.spec_from_loader("ui", loader)); loader.exec_module(ui)
Gst.init(None); got = {"n": 0}
def keep(*a):   # 測試影像沒有限速，每張 5 MB，全部留著會把記憶體用完
    got["n"] += 1; got["last"] = a
print("camera_plugin=%s" % ("ok" if Gst.ElementFactory.make("libcamerasrc").find_property("saturation") else "missing"))
p = ui.camera_pipeline(Gst, Gst.ElementFactory.make("videotestsrc"), (1296, 972), keep)
p.set_state(Gst.State.PLAYING); time.sleep(3); p.set_state(Gst.State.NULL)
w, h, data = got["last"]
Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(data), w * 4)
print("camera_frames=%s" % ("ok" if (w, h, len(data)) == (1296, 972, 1296 * 972 * 4) and got["n"] > 20 else (w, h, len(data), got["n"])))
# 鏡像：左紅右藍的圖畫出來要變成左藍右紅，而且置中
Gtk.init()
r = Gsk.CairoRenderer(); r.realize_for_display(Gdk.Display.get_default())
def corners(mirror, w=4, h=1, turn=0):
    t = Gdk.MemoryTexture.new(2, 1, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(b"\xff\0\0\xff\0\0\xff\xff"), 8)
    s = Gtk.Snapshot(); ui.draw_frame(Graphene, s, t, w, h, mirror, turn)
    d = Gdk.TextureDownloader.new(r.render_texture(s.to_node(), Graphene.Rect().init(0, 0, w, h)))
    d.set_format(Gdk.MemoryFormat.R8G8B8A8); data = d.download_bytes()[0].get_data()
    return "".join("R" if data[i] > 200 else "B" if data[i + 2] > 200 else "." for i in range(0, 16, 4))
print("camera_mirror=%s" % ("ok" if (corners(False), corners(True)) == (".RB.", ".BR.") else (corners(False), corners(True))))
# 直放時鏡頭跟著機身轉，影像要轉回來：左邊的紅色到下面；直放反向則到上面
turned = corners(False, 1, 4, 90), corners(False, 1, 4, 270)
print("camera_turn=%s" % ("ok" if turned == (".BR.", ".RB.") else turned))
EOF
# 傳到主電腦：服務能啟動；名稱能被查到；不是主電腦就拒絕。最後留著彩條，讓 boot-test.sh 從外面用 RTSP 和 ONVIF 接收
U="runuser -u display -- env XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus systemctl --user"
$U start surface-camera-share.service; sleep 3; echo "share_service=$($U is-active surface-camera-share.service)"; $U stop surface-camera-share.service
S=/var/tmp/share; mkdir -p $S/surface-display; echo 10.0.2.2 > $S/surface-display/host; chown -R display: $S
systemd-run -q --unit=camshare -p User=display -p Restart=always -p RestartSec=1 -E SURFACE_CAMERA_TEST=1 -E XDG_CONFIG_HOME=$S \
  -E XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /usr/local/bin/surface-camera-share
sleep 3
python3 - <<'EOF'
import importlib.machinery, importlib.util, socket
loader = importlib.machinery.SourceFileLoader("ui", "/usr/local/share/surface/phosphor/core.py")
ui = importlib.util.module_from_spec(importlib.util.spec_from_loader("ui", loader)); loader.exec_module(ui)
print("share_name=%s" % ("ok" if ui.mdns_lookup("surface-display.local", 3) else "missing"))
c = socket.create_connection(("127.0.0.1", 8554), 5)
try: got = c.recv(100)
except ConnectionError: got = b""
print("share_refuse=%s" % ("ok" if got == b"" else "bad"))
EOF
journalctl -b -u camshare --no-pager | tail -4
echo "--- 記憶體不足"; dmesg | grep -iE "out of memory|oom-kill" | tail -n 5
echo "--- failed"; systemctl --failed --no-legend --plain
if grep -q "Theme pars" /home/display/.local/state/sway.log; then echo ui_css=bad; grep "Theme pars" /home/display/.local/state/sway.log | head -5; else echo ui_css=ok; fi
echo "--- sway.log"; tail -n 25 /home/display/.local/state/sway.log
echo "--- journal"; journalctl -b -p warning --no-pager | grep -v RTKit | tail -n 40
echo SMOKE-END
