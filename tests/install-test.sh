#!/usr/bin/env bash
# 在虛擬機裡測「安裝到內建硬碟」：從 USB 開機，用鍵盤走完畫面上的確認步驟，安裝後拿掉 USB，從內建硬碟開機。
# 接著從本機的假更新伺服器更新一次，再更新到一個主畫面壞掉的版本，確認會自動回到原本的版本。
# 用法：sudo tests/install-test.sh 映像檔 輸出資料夾 更新檔.tar.zst
set -Eeuo pipefail
IMG=$(realpath "${1:?需要映像檔}")
OUT=${2:?需要輸出資料夾}
PKG=$(realpath "${3:?需要更新檔}")
mkdir -p "$OUT"
W=$(mktemp -d /var/tmp/install-test.XXXXXX)
QPID=''
WEB=''
cleanup() { umount -l "$W/mnt" 2>/dev/null || true; for p in $QPID $WEB; do kill "$p" 2>/dev/null || true; done; rm -rf "$W"; }
trap cleanup EXIT
cp --sparse=always "$IMG" "$W/usb.img"
truncate -s 8G "$W/usb.img"
truncate -s 20G "$W/nvme.img"
sfdisk -q "$W/nvme.img" <<'EOF'
label: gpt
size=100MiB, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="EFI system partition"
type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="Basic data partition"
EOF

NIC=none
boot() { # 紀錄檔名、虛擬機裡執行的腳本、其他 qemu 參數
  local log=$1 unit drop
  unit=$(printf '[Unit]\nAfter=multi-user.target\n[Service]\nType=oneshot\nTimeoutStartSec=infinity\nStandardOutput=file:/dev/ttyS0\nStandardError=file:/dev/ttyS0\nExecStart=/bin/sh -c "echo %s | base64 -d | bash"\n' "$(base64 -w0 "$2")" | base64 -w0)
  drop=$(printf '[Unit]\nWants=check.service\n' | base64 -w0)
  shift 2
  cp /usr/share/OVMF/OVMF_VARS_4M.fd "$W/vars.fd"   # 每次都用全新的韌體設定，測通用開機路徑
  accel=tcg; if [ -w /dev/kvm ]; then accel=kvm; fi
  rm -f "$W/mon"
  qemu-system-x86_64 -machine q35,accel=$accel -cpu max -smp 2 -m 4096 -display none \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
    -drive if=pflash,format=raw,file="$W/vars.fd" \
    -drive if=none,id=nv,format=raw,file="$W/nvme.img" -device nvme,drive=nv,serial=INTERNAL1,bootindex=2 \
    -vga none -device virtio-vga,edid=on,xres=2736,yres=1824 -nic "$NIC" -serial file:"$log" \
    -monitor unix:"$W/mon",server,nowait \
    -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.check.service=$unit" \
    -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.multi-user.target=$drop" "$@" &
  QPID=$!
}
wait_for() { # 紀錄檔、文字、最多秒數
  for _ in $(seq 1 "$3"); do
    grep -q "$2" "$1" 2>/dev/null && return 0
    kill -0 "$QPID" 2>/dev/null || return 1
    sleep 1
  done
  return 1
}
keys() { python3 - "$W/mon" "$W" "$@" <<'EOF'
import socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(.5)
for a in sys.argv[3:]:
    if a.startswith("shot:"): s.sendall(f"screendump {sys.argv[2]}/{a[5:]}.ppm\n".encode()); time.sleep(1.5)
    elif a.startswith("wait:"): time.sleep(float(a[5:]))
    else: s.sendall(f"sendkey {a}\n".encode()); time.sleep(.6)
EOF
}

cat > "$W/first.sh" <<'EOF'
sleep 15
export XDG_RUNTIME_DIR=/run/user/$(id -u display)
as() { runuser -u display -- env XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" "$@"; }
echo "root=$(findmnt -no SOURCE /)"
as /usr/local/sbin/surface-install info
mkdir -p /home/display/.config/surface-display; echo full444 > /home/display/.config/surface-display/quality
chown -R display: /home/display/.config
before=$(dd if=/dev/nvme0n1 bs=1M count=8 status=none | sha256sum)
# 沒有確認、確認錯硬碟，都不能動手
as systemctl --no-ask-password start surface-install.service && echo refuse_empty=fail || echo refuse_empty=ok
echo wrong-disk > "$XDG_RUNTIME_DIR/surface-install"
as systemctl --no-ask-password start surface-install.service && echo refuse_wrong=fail || echo refuse_wrong=ok
[ "$before" = "$(dd if=/dev/nvme0n1 bs=1M count=8 iflag=direct status=none | sha256sum)" ] && [ "$(cat /sys/block/nvme0n1/ro)" = 1 ] && echo untouched=ok || echo untouched=fail
systemctl reset-failed surface-install.service
echo INSTALL-READY
for i in $(seq 1 400); do
  s=$(cat /run/surface-install/status)
  [ "$s" = "$old" ] || echo "status $s"; old=$s
  case $s in 100*) break ;; error*畫面上確認*) ;; error*) break ;; esac
  sleep 1
done
sleep 3
echo "ro_after=$(cat /sys/block/nvme0n1/ro) $(cat /sys/block/nvme0n1/nvme0n1p2/ro)"
efibootmgr | grep Phosphor
journalctl -u surface-install.service --no-pager -n 15
echo INSTALL-END
EOF
cat > "$W/second.sh" <<'EOF'
sleep 20
echo "root=$(findmnt -no SOURCE /)"
echo "root_rw=$(findmnt -no OPTIONS / | grep -oE '^(rw|ro)')"
echo "efi=$(findmnt -no SOURCE /boot/efi)"
echo "quality=$(cat /home/display/.config/surface-display/quality)"
echo "kernel=$(uname -r)"
for p in sway surface-ui; do pgrep -u display -f $p > /dev/null && echo "$p=up" || echo "$p=down"; done
touch /root/write-test && echo write=ok
/usr/local/sbin/surface-install info || echo again=refused
cat /etc/phosphor-installed; echo "slot=$(/usr/local/sbin/surface-slot where)"
getcap /usr/bin/ping
echo "sizes=$(lsblk -bnro PARTLABEL,SIZE /dev/nvme0n1 | awk 'NF == 2 {printf "%s:%d ", $1, $2 / 1048576}')"
disk_on() { for i in $(seq 1 30); do grep -q '"on"' /run/surface-disk/status 2>/dev/null && { echo "$1=ok"; return; }; sleep 1; done; echo "$1=fail"; journalctl -u surface-disk.service -u surface-disk-create.service --no-pager -n 25; }
disk_on disk_installed
# 改成舊版安裝的樣子（沒有資料碟），再用畫面上的按鈕所啟動的服務建立
systemctl stop surface-disk.service; mountpoint -q /srv/surface && echo unmount=fail || echo unmount=ok
sfdisk -q --no-reread --no-tell-kernel --delete /dev/nvme0n1 4; partx -d -n 4 /dev/nvme0n1; udevadm settle
runuser -u display -- /usr/local/sbin/surface-disk info
before=$(sfdisk -d /dev/nvme0n1 | grep -E 'phosphor-(esp|a|b)"')
runuser -u display -- systemctl --no-ask-password start surface-disk-create.service && echo create=ok || echo create=fail
[ "$before" = "$(sfdisk -d /dev/nvme0n1 | grep -E 'phosphor-(esp|a|b)"')" ] && echo others_same=ok
disk_on disk_created
# 硬碟頁的空間分佈圖：一般使用者也要讀得到每一段
runuser -u display -- env HOME=/home/display python3 - <<'PY'
import importlib.machinery, importlib.util, sys
sys.dont_write_bytecode = True
l = importlib.machinery.SourceFileLoader("ui", "/usr/local/share/surface/phosphor/core.py")
ui = importlib.util.module_from_spec(importlib.util.spec_from_loader("ui", l)); l.exec_module(ui)
total, parts = ui.disk_map(ui.run(ui.LSBLK)[1])
print(total, parts)
print("map=%s" % ("ok" if [p[0] for p in parts] == ["boot", "system", "spare", "data"] and parts[1][4] > 0 and "剩" in parts[3][3] else "fail"))
PY
runuser -u display -- systemctl --no-ask-password start surface-disk-create.service && echo create_again=fail || echo create_again=refused
systemctl --failed --no-legend
echo SECOND-END
EOF

echo "== 從 USB 安裝"
boot "$OUT/install.txt" "$W/first.sh" -device qemu-xhci -drive if=none,id=usb,format=raw,file="$W/usb.img" -device usb-storage,drive=usb,bootindex=1
if wait_for "$OUT/install.txt" INSTALL-READY 120; then
  # 主畫面 → 設定 → 系統檢查 → 安裝 → 勾選兩項 → 下一步 → 清空並安裝
  keys shift-tab shift-tab ret wait:3 tab tab tab tab tab ret wait:3 shot:check ret wait:3 shot:install1 spc tab spc tab shot:install2 ret wait:2 shot:install3 tab ret wait:6 shot:install4
  wait_for "$OUT/install.txt" INSTALL-END 420 || true
  keys wait:1 shot:install5 || true
fi
kill "$QPID" 2>/dev/null || true; wait "$QPID" 2>/dev/null || true
tr -d '\r' < "$OUT/install.txt" | sed -n '/^root=/,$p'

echo "== 拿掉 USB，從內建硬碟開機"
boot "$OUT/installed.txt" "$W/second.sh"
wait_for "$OUT/installed.txt" SECOND-END 260 || true
keys shot:installed shift-tab shift-tab ret wait:3 tab tab tab ret wait:3 tab ret wait:4 shot:disk || true
kill "$QPID" 2>/dev/null || true; wait "$QPID" 2>/dev/null || true
QPID=
tr -d '\r' < "$OUT/installed.txt" | sed -n '/^root=/,$p'
echo "== 更新"
rm -f "$W/usb.img"      # 後面用不到，先讓出空間
mkdir -p "$W/web/good" "$W/web/bad"
v=$(tar -xOf "$PKG" --zstd ./etc/phosphor-version)
zstd -dqf "$PKG" -o "$W/base.tar"
# 測試用的金鑰：正式的私鑰不在這裡。forged 用另一把簽，要被拒絕
for k in good other; do openssl genpkey -algorithm ed25519 -out "$W/$k.key"; done
openssl pkey -in "$W/good.key" -pubout -out "$W/good.pub"
sign() { openssl pkeyutl -sign -inkey "$W/$1.key" -rawin -in "$2/update.json" -out "$2/update.json.sig"; }
package() { # 資料夾、版本：用同一個系統做出新版本的更新檔
  local d=$W/web/$1 f=phosphor-$2.tar.zst x=$W/change-$1
  mkdir -p "$x/etc"; echo "$2" > "$x/etc/phosphor-version"; cp "$W/good.pub" "$x/etc/phosphor-update.pub"
  if [ "$1" = bad ]; then mkdir -p "$x/usr/local/bin"; printf '#!/bin/sh\nexit 1\n' > "$x/usr/local/bin/surface-ui"; chmod 755 "$x/usr/local/bin/surface-ui"; fi
  cp "$W/base.tar" "$W/new.tar"
  (cd "$x" && find . -type f -print0 | tar --null -T - --owner=0 --group=0 -rf "$W/new.tar")   # 後面的檔案會蓋過前面的
  zstd -q -T0 -1 -f "$W/new.tar" -o "$d/$f"
  printf '{"version": %s, "file": "%s", "size": %s, "sha256": "%s"}\n' "$2" "$f" "$(stat -c %s "$d/$f")" "$(sha256sum "$d/$f" | cut -d' ' -f1)" > "$d/update.json"
  sign good "$d"
}
package good $((v + 1)); package bad $((v + 2))
mkdir -p "$W/web/forged" "$W/web/unsigned"; cp "$W/web/good/update.json" "$W/web/forged"; cp "$W/web/good/update.json" "$W/web/unsigned"; sign other "$W/web/forged"
 rm -f "$W/new.tar" "$W/base.tar"
python3 -m http.server --bind 127.0.0.1 --directory "$W/web" 18080 > /dev/null 2>&1 &
WEB=$!
cat > "$W/third.sh" <<EOF
v=$v
key='$(cat "$W/good.pub")'
EOF
cat >> "$W/third.sh" <<'EOF'
now=$(cat /etc/phosphor-version)
echo "BOOT version=$((now - v)) root=$(findmnt -no SOURCE /) slot=$(/usr/local/sbin/surface-slot where)"
get() {
  echo "http://10.0.2.2:18080/$1" > /etc/phosphor-update
  for i in $(seq 1 30); do nm-online -q -t 2 && break; done
  runuser -u display -- systemctl --no-ask-password start surface-update.service
  echo "update_$1 $(cat /run/surface-update/status)"
  journalctl -u surface-update.service --no-pager -n 5
}
apply() { sync; runuser -u display -- systemctl --no-ask-password start surface-update-apply.service; }
share() { # 等外面的測試存取資料碟
  for i in $(seq 1 60); do nft list set inet filter disk_clients | grep -q 10.0.2.2 && grep -q '"on"' /run/surface-disk/status && break; sleep 1; done
  echo "disk_clients=$(nft list set inet filter disk_clients | grep -o 'elements.*')"
  echo "$1 $(cat /home/display/.config/surface-display/disk-password)"
}
case $((now - v)) in
  0) if [ -e /var/lib/surface/update-ready ]; then   # 沒有按更新，平常重新開機要維持原本的版本
       echo "still_old ready=$(( $(cat /var/lib/surface/update-ready) - v ))"
       echo NOTICE-READY; sleep 25; apply; exit
     fi
     sleep 5; echo 10.0.2.2 > /home/display/.config/surface-display/host; chown display: /home/display/.config/surface-display/host
     share DISK-READY; for i in $(seq 1 200); do
       [ -e /srv/surface/files/finished ] && break
       grep -q drop.bin /run/surface-disk/status && busy=ok
       sleep 1
     done
     echo "disk_busy=${busy:-fail}"
     echo "disk_dropped=$(sha256sum < /srv/surface/files/drop.bin | cut -c1-64)"
     ls -ln /srv/surface/files; journalctl -u surface-disk.service --no-pager -n 15
     echo keep-me > /home/display/.config/surface-display/marker; echo mid=$(cat /etc/machine-id)
     echo "$key" > /etc/phosphor-update.pub
     for x in forged unsigned; do get $x > /dev/null; grep -q 簽章 /run/surface-update/status && [ ! -e /var/lib/surface/update-ready ] && echo "refused_$x=ok"; done
     get good; sync; systemctl reboot ;;
  1) if [ -e /var/lib/surface/update-pending ] || [ -e /var/lib/surface/update-failed ]; then
       for i in $(seq 1 20); do [ -e /var/lib/surface/update-failed ] && break; sleep 1; done
       echo "rolled_back failed=$(( $(cat /var/lib/surface/update-failed) - v )) slot=$(/usr/local/sbin/surface-slot where)"
       echo UPDATE-END
     else
       echo mid=$(cat /etc/machine-id); echo "marker=$(cat /home/display/.config/surface-display/marker)"
       sleep 2; echo "trial=$(( $(cat /run/surface-update/trial) - v ))"
       for i in $(seq 1 120); do [ "$(/usr/local/sbin/surface-slot where)" = "b b " ] && break; sleep 1; done
       sleep 2; echo "confirmed=$(/usr/local/sbin/surface-slot where)"
       echo "done=$(( $(cat /var/lib/surface/update-done) - v ))"; [ -e /run/surface-update/trial ] || echo trial_gone=ok
       share DISK-AGAIN; echo "disk_kept=$(sha256sum < /srv/surface/files/test.bin | cut -c1-64)"
       get bad; apply
     fi ;;
  2) echo "bad version is running" ;;
esac
EOF
# 平常是 5 分鐘；正常的版本 60 秒就會確認，所以 100 秒足夠分辨
drop=$(printf '[Service]\nEnvironment=PHOSPHOR_TRIAL_LIMIT=100\n' | base64 -w0)
NIC=user,hostfwd=tcp:127.0.0.1:1445-:445
smb() { # 密碼、指令。和 Windows 11 一樣要求簽章
  timeout 60 smbclient //127.0.0.1/Surface -p 1445 -U "display%$1" -m SMB3 --option='client signing=required' -c "$2" 2>&1
}
head -c 60000000 /dev/urandom > "$W/test.bin"
boot "$OUT/update.txt" "$W/third.sh" -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.surface-update-confirm.service=$drop"
if wait_for "$OUT/update.txt" DISK-READY 240; then
  sleep 1; pw=$(tr -d '\r' < "$OUT/update.txt" | sed -n 's/^DISK-READY //p' | head -1)
  {
    smb wrong-wrong-wron 'ls' && echo wrong_password=fail || echo wrong_password=refused
    smb '' 'ls' && echo no_password=fail || echo no_password=refused
    smb "$pw" "lcd $W; put test.bin; mkdir 資料夾; get test.bin back.bin; ls" && cmp "$W/test.bin" "$W/back.bin" && echo transfer=ok || echo transfer=fail
    # 上傳到一半斷線：要能馬上重新連線、重新上傳，內容完整
    timeout -k 5 120 python3 "$(dirname "$0")/drop-test.py" "$pw" "$W/test.bin" && echo dropped=ok || echo dropped=fail
    smb "$pw" "lcd $W; put vars.fd finished" > /dev/null || true
  } > "$OUT/disk.txt" 2>&1
  cat "$OUT/disk.txt"
fi
if wait_for "$OUT/update.txt" NOTICE-READY 300; then sleep 18; keys shot:notice || true; fi
wait_for "$OUT/update.txt" UPDATE-END 720 || true
kill "$QPID" 2>/dev/null || true; wait "$QPID" 2>/dev/null || true
QPID=
tr -d '\r' < "$OUT/update.txt" | grep -aE '^(BOOT|disk_|refused_|update_|mid=|marker=|confirmed=|rolled_back|still_old|done=|trial|bad version|UPDATE)|surface-update' || true
[ "$(tr -d '\r' < "$OUT/update.txt" | grep -a '^mid=' | sort -u | wc -l)" = 1 ] || { echo "沒有通過：更新後 machine-id 改變" >&2; badid=1; }

for n in check install1 install2 install3 install4 install5 installed disk notice; do
  if [ -s "$W/$n.ppm" ]; then pnmtopng "$W/$n.ppm" > "$OUT/$n.png"; fi
done

if [ -n "${KEEP:-}" ]; then mv "$W/nvme.img" "$KEEP"; fi   # 留給 vault-test.sh 接著用

bad=0
check() { grep -qE "^$2" <(tr -d '\r' < "$OUT/$1.txt") || { echo "沒有通過：$1 $2" >&2; bad=1; }; }
check install 'root=/dev/sd'
check install 'content=Windows'
for t in refuse_empty refuse_wrong untouched; do check install "$t=ok"; done
check install 'status 100'
check install 'ro_after=1 1'
check install 'Boot.*Phosphor'
check installed 'root=/dev/nvme0n1p2'
check installed 'root_rw=rw'
check installed 'efi=/dev/nvme0n1p1'
check installed 'quality=full444'
check installed 'kernel=.*surface'
check installed 'sway=up'
check installed 'surface-ui=up'
check installed 'write=ok'
check installed 'again=refused'
check installed 'slot=a a'
[ -z "${badid:-}" ] || bad=1
check installed 'sizes=.*phosphor-esp:512 phosphor-a:3840 phosphor-b:3840 phosphor-data:1[0-9]{4} '
for t in disk_installed unmount create others_same disk_created map; do check installed "$t=ok"; done
check installed 'create_again=refused'
for t in wrong_password=refused no_password=refused transfer=ok dropped=ok; do check disk "$t"; done
check update 'disk_clients=.*10.0.2.2'
check update 'disk_busy=ok'
check update "disk_dropped=$(sha256sum < "$W/test.bin" | cut -c1-64)"
check update "disk_kept=$(sha256sum < "$W/test.bin" | cut -c1-64)"
check update 'BOOT version=0 root=/dev/nvme0n1p2 slot=a a'
check update 'refused_forged=ok'
check update 'refused_unsigned=ok'
check update 'update_good .*"ready"'
check update 'still_old ready=1'
check update 'done=1'
check update 'trial=1'
check update 'trial_gone=ok'
check update 'BOOT version=1 root=/dev/nvme0n1p3 slot=b a'
check update 'marker=keep-me'
check update 'confirmed=b b'
check update 'update_bad .*"ready"'
check update 'BOOT version=2 root=/dev/nvme0n1p2 slot=a b'
check update 'rolled_back failed=2 slot=b b'
exit $bad
