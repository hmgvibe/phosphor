#!/usr/bin/env bash
# 在虛擬機裡從 USB 開機，確認能進入主畫面。用法：sudo tests/boot-test.sh 映像檔 輸出資料夾
# 虛擬機沒有 Surface 的觸控、Wi-Fi 和 Intel 顯示卡，這些只能在實機上測。
set -Eeuo pipefail
IMG=$(realpath "${1:?需要映像檔}")
OUT=${2:?需要輸出資料夾}
mkdir -p "$OUT"
W=$(mktemp -d /var/tmp/boot-test.XXXXXX)
QPID=
cleanup() { [ -z "$QPID" ] || kill "$QPID" 2>/dev/null || true; rm -rf "$W"; }
trap cleanup EXIT

cp --sparse=always "$IMG" "$W/usb.img"
# 放進假的設定，測第一次開機的還原
python3 - "$W/settings.tar" <<'EOF'
import io, sys, tarfile
with tarfile.open(sys.argv[1], "w", format=tarfile.GNU_FORMAT) as t:
    for name, data in {"wifi/測試 網路.nmconnection": "[connection]\nid=restore-test\ntype=wifi\nautoconnect=false\n[wifi]\nssid=restore-test\n",
                       "display/quality": "wifi\n", "moonlight/Moonlight.conf": "[General]\nrestored=1\n"}.items():
        info = tarfile.TarInfo(name); info.size = len(data.encode()); t.addfile(info, io.BytesIO(data.encode()))
EOF
python3 "$(dirname "$0")/../tools/add-settings.py" "$W/usb.img" "$W/settings.tar"
truncate -s 8G "$W/usb.img"      # 比映像大，順便測自動擴展
truncate -s 1G "$W/nvme.img"     # 假的內建硬碟，測唯讀保護
cp /usr/share/OVMF/OVMF_VARS_4M.fd "$W/vars.fd"

script=$(base64 -w0 "$(dirname "$0")/smoke-in-vm.sh")
unit=$(base64 -w0 <<EOF
[Unit]
After=multi-user.target surface-grow-root.service
[Service]
Type=oneshot
StandardOutput=file:/dev/ttyS0
StandardError=file:/dev/ttyS0
ExecStartPre=/bin/sleep 25
ExecStart=/bin/sh -c 'echo $script | base64 -d | sh'
EOF
)
# 第二段：截圖完成後，用假的主電腦測自動連線、熄屏和喚醒
script=$(base64 -w0 "$(dirname "$0")/auto-in-vm.sh")
auto=$(base64 -w0 <<EOF
[Unit]
After=multi-user.target smoke.service
[Service]
Type=oneshot
StandardOutput=file:/dev/ttyS0
StandardError=file:/dev/ttyS0
ExecStartPre=/bin/sleep 50
ExecStart=/bin/sh -c 'echo $script | base64 -d | sh'
EOF
)
drop=$(printf '[Unit]\nWants=smoke.service auto.service\n' | base64 -w0)
# TEST_ENV：只在虛擬機裡加進 Sway 的環境變數。
# 軟體繪圖用多執行緒時，畫面會在還沒畫完就送到虛擬螢幕，留下 64 像素一格的舊畫面，所以改成單執行緒
early=$(printf '[Unit]\nDefaultDependencies=no\nBefore=basic.target\n[Service]\nType=oneshot\nExecStart=/bin/sh -c "echo export %s > /run/surface-test.env"\n' "${TEST_ENV:-LP_NUM_THREADS=0}" | base64 -w0)
edrop=$(printf '[Unit]\nWants=testenv.service\n' | base64 -w0)

GPU=${GPU:-virtio-vga,edid=on,xres=2736,yres=1824}
accel=tcg
if [ -w /dev/kvm ]; then accel=kvm; fi
echo "虛擬機加速：$accel"
qemu-system-x86_64 -machine q35,accel=$accel -cpu max -smp 2 -m 4096 -display none \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file="$W/vars.fd" \
  -device qemu-xhci -drive if=none,id=usb,format=raw,file="$W/usb.img" \
  -device usb-storage,drive=usb,bootindex=1 \
  -drive if=none,id=nv,format=raw,file="$W/nvme.img" -device nvme,drive=nv,serial=internal \
  -vga none -device "$GPU" -nic user,hostfwd=tcp:127.0.0.1:18554-:8554,hostfwd=tcp:127.0.0.1:18555-:8555 -serial file:"$OUT/serial.txt" \
  -monitor unix:"$W/mon",server,nowait \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.smoke.service=$unit" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.auto.service=$auto" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.multi-user.target=$drop" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.testenv.service=$early" \
  -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.basic.target=$edrop" &
QPID=$!

# 開機動畫：從一開始就連續截圖，看到主畫面後結束
pngtopnm "$(dirname "$0")/../overlay/usr/share/plymouth/themes/phosphor/final.png" > "$W/final.ppm"
for _ in $(seq 1 50); do [ -S "$W/mon" ] && break; sleep .1; done
splash=0
python3 "$(dirname "$0")/watch-splash.py" "$W/mon" "$OUT/serial.txt" "$W/final.ppm" "$W" || splash=1

for _ in $(seq 1 90); do
  sleep 2
  grep -q SMOKE-END "$OUT/serial.txt" 2>/dev/null && break
  kill -0 "$QPID" 2>/dev/null || break
done
# 主畫面 → Enter 進入「設定主電腦」→ 返回主畫面 → 設定頁 → Wi-Fi 頁 → 返回設定頁 → 返回主畫面 → 打開電源彈窗，各截一張
# 主按鈕往回數，前面依序是電源、設定。Wi-Fi 頁沒有網路時，空的清單本身會先得到焦點（GTK 的預設），所以要多按一次才到返回
python3 - "$W/mon" "$W" <<'EOF' || true
import socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(.5)
for cmd, wait in ((f"screendump {sys.argv[2]}/first.ppm", 2), (f"screendump {sys.argv[2]}/home.ppm", 3), ("sendkey ret", 3), (f"screendump {sys.argv[2]}/host.ppm", 3),
                  ("sendkey shift-tab", 1), ("sendkey ret", 3), (f"screendump {sys.argv[2]}/back.ppm", 3),
                  *[("sendkey shift-tab", .4)] * 2, ("sendkey ret", 3), (f"screendump {sys.argv[2]}/settings.ppm", 3),
                  ("sendkey ret", 6), (f"screendump {sys.argv[2]}/wifi.ppm", 3), *[("sendkey shift-tab", 1)] * 2, ("sendkey ret", 3),
                  ("sendkey shift-tab", 1), ("sendkey ret", 3), ("sendkey shift-tab", .4), ("sendkey ret", 3), (f"screendump {sys.argv[2]}/power.ppm", 3), ("sendkey ret", 2)):
    s.sendall((cmd + "\n").encode()); time.sleep(wait)
EOF
# 等第二段測完；看到 AUTO-KEY 就按一個鍵，模擬有人碰了一下
key=; enter=; toast=; menu=; tall=; power=0
for i in $(seq 1 220); do
  sleep 2
  if [ "$i" -gt 60 ] && ! grep -q AUTO-BEGIN "$OUT/serial.txt"; then echo "第二段測試沒有開始"; break; fi
  if [ -z "$key" ] && grep -q AUTO-KEY "$OUT/serial.txt"; then
    key=1
    python3 -c 'import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(.5); s.sendall(b"sendkey shift\n"); time.sleep(1)' "$W/mon" || true
  fi
  if [ "$power" -lt "$(grep -c AUTO-POWER "$OUT/serial.txt" || true)" ]; then
    power=$((power + 1))
    python3 -c 'import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(.5); s.sendall(b"system_powerdown\n"); time.sleep(1)' "$W/mon" || true
  fi
  if [ -z "$enter" ] && grep -q AUTO-ENTER "$OUT/serial.txt"; then
    enter=1
    python3 -c 'import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(.5); s.sendall(f"screendump {sys.argv[2]}/find.ppm\n".encode()); time.sleep(2); s.sendall(b"sendkey ret\n"); time.sleep(1)' "$W/mon" "$W" || true
  fi
  if [ -z "$toast" ] && grep -q TOAST-SHOT "$OUT/serial.txt"; then
    toast=1
    python3 -c 'import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(.5); s.sendall(f"screendump {sys.argv[2]}/toast.ppm\n".encode()); time.sleep(2)' "$W/mon" "$W" || true
  fi
  if [ -z "$tall" ] && grep -q PORTRAIT-SHOT "$OUT/serial.txt"; then
    tall=1
    python3 -c 'import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(.5); s.sendall(f"screendump {sys.argv[2]}/raw.ppm\n".encode()); time.sleep(2)' "$W/mon" "$W" || true
    pnmflip -rotate90 "$W/raw.ppm" > "$W/tall.ppm" || true   # 螢幕順時針轉了 90 度，轉回來才是看到的樣子
  fi
  if [ -z "$menu" ] && grep -q MOONLIGHT-SHOT "$OUT/serial.txt"; then
    menu=1
    python3 -c 'import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(.5); s.sendall(f"screendump {sys.argv[2]}/moonlight.ppm\n".encode()); time.sleep(2)' "$W/mon" "$W" || true
  fi
  if grep -q AUTO-END "$OUT/serial.txt"; then break; fi
  kill -0 "$QPID" 2>/dev/null || break
done
# 從虛擬機外面接收鏡頭畫面（彩條），並用 Windows 加入攝影機時的方式詢問影像位址
curl -sS --max-time 20 -H "Content-Type: application/soap+xml" --data '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body><GetStreamUri xmlns="http://www.onvif.org/ver10/media/wsdl"/></s:Body></s:Envelope>' \
  http://127.0.0.1:18555/onvif/media_service > "$W/onvif.xml" || true
timeout 60 ffmpeg -hide_banner -loglevel error -rtsp_transport tcp -i rtsp://127.0.0.1:18554/camera -t 6 -c copy -y "$W/camera.mp4" || true
ffprobe -v error -count_frames -show_entries stream=codec_name,width,height,nb_read_frames -of csv=p=0 "$W/camera.mp4" > "$W/camera.txt" 2> "$W/camera.err" || true
echo "鏡頭串流：$(cat "$W/camera.txt")，錯誤 $(wc -l < "$W/camera.err") 行"; head -5 "$W/camera.err"
ffmpeg -v error -i "$W/camera.mp4" -frames:v 1 -y "$OUT/camera.png" || true
poweroff=fail   # 電量 3%：約 1 分鐘後要自己正常關機
for _ in $(seq 1 100); do
  kill -0 "$QPID" 2>/dev/null || { grep -q BATTERY-LOW "$OUT/serial.txt" && poweroff=ok; break; }
  sleep 2
done
echo "低電量自動關機：$poweroff"
tr -d '\r' < "$OUT/serial.txt" | sed -n '/AUTO-BEGIN/,/AUTO-END/p'
for n in splash splash-dirty splash-gap first home host back settings wifi power find toast tall moonlight; do
  if [ -s "$W/$n.ppm" ]; then pnmtopng "$W/$n.ppm" > "$OUT/$n.png"; fi
done

tr -d '\r' < "$OUT/serial.txt" | sed -n '/GRIM-BEGIN/,/GRIM-END/p' | grep -v GRIM | base64 -d > "$OUT/sway-view.png" || true
pngtopnm "$OUT/sway-view.png" > "$W/view.ppm" || true
tr -d '\r' < "$OUT/serial.txt" | sed -n '/SMOKE-BEGIN/,/SMOKE-END/p' | sed '/GRIM-BEGIN/,/GRIM-END/d'
check() { grep -qE "^$1" <(tr -d '\r' < "$OUT/serial.txt") || { echo "沒有通過：$1" >&2; bad=1; }; }
bad=0
check 'kernel=.*surface'
check 'nvme_ro=1'
check 'root_mb=[67][0-9]{3}$'
check 'sway=up'
check 'splash_ended=ok'
check 'splash_played=ok'
[ $splash = 0 ] || { echo "沒有通過：開機動畫" >&2; bad=1; }
check 'surface-ui=up'
check 'ui_css=ok'
check 'swayidle=up'
check 'idle=1'
check 'restore_wifi=ok'
check 'restore_files=ok'
check 'restore_cleaned=ok'
check 'camera_service=ok'
check 'camera_modules=5'
check 'camera_plugin=ok'
check 'camera_frames=ok'
check 'camera_mirror=ok'
check 'camera_turn=ok'
check 'share_service=active'
check 'share_name=ok'
check 'share_refuse=ok'
IFS=, read -r codec cw ch frames < "$W/camera.txt" || true
if [ "$codec,$cw,$ch" != h264,1920,1080 ] || [ "${frames:-0}" -lt 60 ] || [ -s "$W/camera.err" ]; then
  echo "沒有通過：從外面接收鏡頭畫面" >&2; bad=1
fi
grep -q "rtsp://.*:8554/camera" "$W/onvif.xml" || { echo "沒有通過：ONVIF 影像位址" >&2; bad=1; }
for t in find find_name connect offline close blank wake blank2 resume power_off power_stays power_on power_stays_on; do check "auto_$t=ok"; done
for t in battery charging brightness brightness_gone; do check "toast_$t=ok"; done
check 'brightness_saved=ok'
check 'portrait_on=ok'
check 'portrait_kept=ok'
check 'portrait_off=ok'
check 'moonlight_window=ok'
[ $poweroff = ok ] || { echo '沒有通過：低電量自動關機' >&2; bad=1; }
check 'moonlight_scale=2$'
check 'NetworkManager=active'
check 'nftables=active'
# 畫面要是正確大小、底色鋪滿，而且看得到藍色主按鈕
python3 - "$W/view.ppm" "$W/first.ppm" "$W/home.ppm" "$W/host.ppm" "$W/back.ppm" "$W/power.ppm" "$W/tall.ppm" <<'EOF' || bad=1
import sys
bad = False
for path in sys.argv[1:6]:
    with open(path, "rb") as f:
        assert f.readline().strip() == b"P6"
        w, h = map(int, f.readline().split()); f.readline(); d = f.read()
    px = [d[i:i + 3] for i in range(0, len(d) - 2, 3 * 97)]
    near = lambda p, c: all(abs(a - b) <= 6 for a, b in zip(p, c))
    bg = sum(near(p, (0x10, 0x14, 0x18)) for p in px) / len(px)
    blue = sum(near(p, (0x2f, 0x6f, 0xde)) for p in px) / len(px)
    print(f"{path.rsplit('/', 1)[-1]}: {w}x{h} 底色 {bg:.0%} 主按鈕 {blue:.2%}")
    # 輸入頁還沒輸入時，配對鍵是暗的，所以不檢查藍色
    if (w, h) != (2736, 1824) or bg < .4 or (blue < .001 and "host" not in path):
        print("  畫面不正確"); bad = True
# 設定頁要和主畫面不同，返回後要變回主畫面（時鐘可能跳一分鐘，所以容許一點差異）
def pixels(path):
    with open(path, "rb") as f:
        f.readline(); f.readline(); f.readline(); d = f.read()
    return [d[i:i + 3] for i in range(0, len(d) - 2, 3 * 97)]
home, host, back = map(pixels, sys.argv[3:6])
diff = lambda a, b: sum(p != q for p, q in zip(a, b)) / len(a)
print(f"和主畫面的差異：設定頁 {diff(home, host):.1%}，返回後 {diff(home, back):.1%}")
if diff(home, host) < .1 or diff(home, back) > .03:
    print("  沒有正確切換頁面"); bad = True
# 電源彈窗：看得到紅色的關機鍵，而且背後的主畫面變暗
red = sum(all(abs(a - b) <= 6 for a, b in zip(p, (0x8c, 0x2f, 0x39))) for p in pixels(sys.argv[6])) / len(home)
print(f"電源彈窗：關機鍵 {red:.2%}，和主畫面的差異 {diff(home, pixels(sys.argv[6])):.1%}")
if red < .01 or diff(home, pixels(sys.argv[6])) < .5:
    print("  電源彈窗不正確"); bad = True
# 直放：面板要在下方，而且滿到兩邊；上面都是底色
try:
    with open(sys.argv[7], "rb") as f:
        f.readline(); w, h = map(int, f.readline().split()); f.readline(); d = f.read()
    at = lambda x, y: tuple(d[3 * (w * y + x):3 * (w * y + x) + 3])
    spots = [at(x, y) for x, y in ((60, 2500), (1760, 2500), (60, 900), (1760, 900))]
    print(f"直放：{w}x{h} {spots}")
    if (w, h) != (1824, 2736) or spots[0] != spots[1] or spots[2] != spots[3] or spots[0] == spots[2]:
        print("  直放的版面不正確"); bad = True
except (OSError, ValueError, IndexError) as e:
    print("  沒有直放的截圖", e); bad = True
# 日期和時鐘的筆畫左緣要和 logo 對齊（x = 112）
with open(sys.argv[2], "rb") as f:
    f.readline(); w, h = map(int, f.readline().split()); f.readline(); d = f.read()
bands = []  # 左半邊每一段文字：[開始列, 結束列, 最左的亮點]
for y in range(900, 1780):
    row = d[3 * w * y + 1:3 * (w * y + 1300):3]  # 綠色通道
    x = next((i for i, v in enumerate(row) if v > 0x58), None)
    if x is None: continue
    if bands and y - bands[-1][1] <= 12: bands[-1][1] = y; bands[-1][2] = min(bands[-1][2], x)
    else: bands.append([y, y, x])
print("文字左緣：", bands)
if len(bands) != 2 or any(abs(b[2] - 112) > 4 for b in bands):
    print("  時鐘和日期沒有對齊"); bad = True
# logo：左緣也要在 x = 112，而且看得到黃色的太陽
rows = [d[3 * w * y:3 * (w * y + 700)] for y in range(90, 200)]
left = min((i for r in rows for i in range(700) if r[3 * i + 1] > 0x58), default=-1)
sun = sum(all(abs(a - b) <= 6 for a, b in zip(r[3 * i:3 * i + 3], (0xff, 0xc4, 0x66))) for r in rows for i in range(700))
print(f"logo：左緣 {left}，太陽 {sun} 點")
if abs(left - 112) > 3 or sun < 80:
    print("  logo 不正確"); bad = True
sys.exit(bad)
EOF
exit $bad
