#!/usr/bin/env bash
# 在虛擬機裡測開機 PIN 與加密，用軟體模擬的安全晶片（swtpm）。接著用 install-test.sh 留下的硬碟。
# 放進假的 Wi-Fi 密碼、配對和檔案，加密後直接翻找整個硬碟，一個都不能找到。
# 用法：sudo tests/vault-test.sh 內建硬碟的映像 輸出資料夾 更新檔.tar.zst
set -Eeuo pipefail
NV=$(realpath "${1:?需要硬碟映像}")
OUT=${2:?需要輸出資料夾}
PKG=$(realpath "${3:?需要更新檔}")
mkdir -p "$OUT"
W=$(mktemp -d /tmp/vault-test.XXXXXX)      # swtpm 的 AppArmor 只允許 /tmp
QPID='' WEB=''
cleanup() { for p in $QPID $WEB; do kill "$p" 2>/dev/null || true; done; rm -rf "$W"; }
trap cleanup EXIT
LOG=$OUT/vault.txt
mkdir "$W/web" "$W/tpm"; ln "$PKG" "$W/web/new.tar.zst" 2>/dev/null || cp "$PKG" "$W/web/new.tar.zst"
python3 -m http.server --bind 127.0.0.1 --directory "$W/web" 18081 > /dev/null 2>&1 &
WEB=$!

# 在 20 GB 裡找字串；一段一段讀，才不會占滿記憶體
cat > "$W/scan.py" <<'EOF'
import os, sys
words = [w.encode() for w in ("TopSecretNet", "hunter2-wifi-psk", "PAIRKEY-9f3a", "secret-letter", "dear-diary-7c1", "old-data-55e1")]
found, fd, end = dict.fromkeys(words, 0), os.open(sys.argv[1], os.O_RDONLY), 0
size = os.lseek(fd, 0, os.SEEK_END)
at, tail = 0, b""
while at < size:
    if os.path.isfile(sys.argv[1]):         # 映像檔裡沒寫過的地方直接跳過
        try:
            data = os.lseek(fd, at, os.SEEK_DATA)
        except OSError:
            break
        if data - at > 1 << 20:
            at, tail = data, b""
    chunk = os.pread(fd, 16 << 20, at)
    if not chunk:
        break
    block = tail + chunk
    for w in words:
        found[w] += block.count(w)
    tail, at = block[-32:], at + len(chunk)
print(" ".join(f"{w.decode()}:{n}" for w, n in found.items()))
EOF

cat > "$W/vm.sh" <<EOF
scan() { echo '$(base64 -w0 "$W/scan.py")' | base64 -d > /run/scan.py; python3 /run/scan.py "\$1"; }
EOF
cat >> "$W/vm.sh" <<'EOF'
sleep 12
STEP=/var/lib/surface/vault-test; step=$(cat $STEP 2>/dev/null || echo 0); next() { echo "$1" > $STEP; sync; }
H=/home/display; N=/etc/NetworkManager/system-connections
ask() { runuser -u display -- python3 -c '
import json, socket, sys
s = socket.socket(socket.AF_UNIX); s.connect("/run/surface-vault.sock"); s.sendall(sys.argv[1].encode() + b"\n")
got = b""
while not got.endswith(b"\n"):
    part = s.recv(4096)
    if not part: break
    got += part
print(got.decode().strip())' "$1"; }
ok() { echo "$1=$(ask "$2" | grep -q '"ok": true' && echo ok || echo no)"; }
disk_on() { for i in $(seq 1 30); do grep -q '"on"' /run/surface-disk/status 2>/dev/null && { echo "$1=ok"; return; }; sleep 1; done; echo "$1=fail"; journalctl -u surface-disk.service --no-pager -n 15; }
have() { [ "$(cat $H/.config/pair 2>/dev/null)" = PAIRKEY-9f3a ] && [ "$(cat $H/Downloads/secret-letter.txt 2>/dev/null)" = dear-diary-7c1 ] &&
  nmcli -t -f NAME connection | grep -q TopSecretNet && [ "$(stat -c %U $H/Downloads/secret-letter.txt)" = display ] && echo "$1=ok" || echo "$1=no"; }
where() { /usr/local/sbin/surface-slot where; }
echo "STEP $step slot=$(where)"; ls -l /dev/tpmrm0
case $step in
0) printf '[connection]\nid=TopSecretNet\ntype=wifi\nautoconnect=false\n[wifi]\nssid=TopSecretNet\n[wifi-security]\nkey-mgmt=wpa-psk\npsk=hunter2-wifi-psk\n' > $N/TopSecretNet.nmconnection
   chmod 600 $N/TopSecretNet.nmconnection; nmcli connection reload
   as() { runuser -u display -- sh -c "$1"; }
   as "mkdir -p $H/Downloads $H/.config; echo PAIRKEY-9f3a > $H/.config/pair; echo dear-diary-7c1 > $H/Downloads/secret-letter.txt"
   disk_on disk_before; as 'echo old-data-55e1 > /srv/surface/files/old.txt'; sync; echo 3 > /proc/sys/vm/drop_caches
   have before; echo "raw_before $(scan "$(findmnt -no SOURCE /)")"
   ask '{"do":"info"}'
   KEY=$(ask '{"do":"key"}' | sed 's/.*"key": "\([a-z0-9]*\)".*/\1/'); echo "$KEY" > /var/lib/surface/test-key
   ok refuse_files '{"do":"setup","pin":"482913","key":"'"$KEY"'"}'
   ok refuse_pin '{"do":"setup","pin":"12","key":"'"$KEY"'","erase":true}'
   have untouched; [ -e /etc/phosphor-vault ] && echo unmarked=no || echo unmarked=ok; disk_on disk_untouched
   t=$(date +%s); r=$(ask '{"do":"setup","pin":"482913","key":"'"$KEY"'","erase":true}'); echo "setup $r took $(($(date +%s) - t))s"
   cat /etc/phosphor-vault | grep CLEAN; have after; disk_on disk_after; [ ! -e /srv/surface/files/old.txt ] && echo erased=ok
   findmnt -no OPTIONS /srv/surface | grep -q noexec && echo noexec=ok
   lsblk -o NAME,TYPE,FSTYPE,MOUNTPOINTS /dev/nvme0n1; journalctl -u 'surface-vault@*' --no-pager -n 20
   runuser -u display -- env HOME=$H python3 - <<'PY'
import importlib.machinery, importlib.util, sys
sys.dont_write_bytecode = True
l = importlib.machinery.SourceFileLoader("ui", "/usr/local/share/surface/phosphor/core.py")
ui = importlib.util.module_from_spec(importlib.util.spec_from_loader("ui", l)); l.exec_module(ui)
last = ui.disk_map(ui.run(ui.LSBLK)[1])[1][-1]
print("map=%s" % ("ok" if last[1] == "資料碟（已加密）" and "剩" in last[3] else repr(last)))
PY
   next 1; systemctl reboot ;;
1) have locked_hidden; [ ! -e /dev/mapper/surface-vault ] && echo locked=ok; mountpoint -q /srv/surface || echo disk_locked=ok
   echo "journal_plain=$(find /var/log/journal -type f | wc -l)"
   ask '{"do":"unlock","pin":"111119"}'; ask '{"do":"verify","pin":"482913"}'; [ ! -e /run/surface-vault/open ] && echo wrong_refused=ok
   runuser -u nobody -- python3 -c 'import socket; socket.socket(socket.AF_UNIX).connect("/run/surface-vault.sock")' 2>/dev/null && echo others=fail || echo others=refused
   echo LOCK-READY; for i in $(seq 1 60); do [ -e /run/surface-vault/open ] && break; sleep 1; done
   sleep 3; have unlocked; disk_on disk_unlocked; echo "journal_vault=$(find /var/log/journal -type f | wc -l)"; echo UNLOCK-SHOT; sleep 5
   ok verify '{"do":"verify","pin":"482913"}'; ok change '{"do":"change","pin":"482913","new":"735190"}'; ok verify_old '{"do":"verify","pin":"482913"}'; ok verify_new '{"do":"verify","pin":"735190"}'
   mkdir -p /srv/surface/update; python3 -c 'import urllib.request; urllib.request.urlretrieve("http://10.0.2.2:18081/new.tar.zst", "/srv/surface/update/new.tar.zst")'
   /usr/local/sbin/surface-slot stage /srv/surface/update/new.tar.zst | tail -1
   rm /srv/surface/update/new.tar.zst; next 2; sync; echo 3 > /proc/sys/vm/drop_caches
   /usr/local/sbin/surface-slot try && mkdir -p /run/other && mount -o ro /dev/nvme0n1p2 /run/other && mkdir -p /run/x && cp $STEP /var/lib/surface/test-key /run/x
   [ -e /run/other/etc/phosphor-vault ] && [ ! -e /run/other/home/display/.config/pair ] && echo update_clean=ok; umount /run/other
   mount /dev/nvme0n1p2 /run/other; cp /run/x/* /run/other/var/lib/surface/; umount /run/other; systemctl reboot ;;
2) have locked_new; sleep 25; next 3; systemctl reboot ;;      # 沒有輸入 PIN 就重新開機：不能當成新版壞掉
3) sleep 8; ok unlock_new '{"do":"unlock","pin":"735190"}'; have kept; disk_on disk_kept
   for i in $(seq 1 150); do [ "$(where)" = "a a " ] && break; sleep 1; done; echo "confirmed=$(where)"
   next 4; echo SCAN-READY; systemctl poweroff ;;
4) r=$(ask '{"do":"unlock","pin":"735190"}'); echo "new_tpm $r"; [ ! -e /run/surface-vault/open ] && echo tpm_gone=refused
   ok recover_wrong '{"do":"recover","key":"aaaaaaaaaaaaaaaaaaaaaaaa","pin":"246813"}'
   ok recover '{"do":"recover","key":"'"$(cat /var/lib/surface/test-key)"'","pin":"246813"}'; have recovered; next 5; systemctl reboot ;;
5) ok unlock_recovered '{"do":"unlock","pin":"246813"}'; have final
   systemctl --failed --no-legend; journalctl -b -u 'surface-vault@*' -u surface-update-confirm.service --no-pager -n 20; echo VAULT-END ;;
esac
EOF

boot() {
  local unit drop accel=tcg
  unit=$(printf '[Unit]\nAfter=multi-user.target\n[Service]\nType=oneshot\nTimeoutStartSec=infinity\nStandardOutput=file:/dev/ttyS0\nStandardError=file:/dev/ttyS0\nExecStart=/bin/sh -c "echo %s | base64 -d | bash"\n' "$(base64 -w0 "$W/vm.sh")" | base64 -w0)
  drop=$(printf '[Unit]\nWants=check.service\n' | base64 -w0)
  if [ -w /dev/kvm ]; then accel=kvm; fi
  cp /usr/share/OVMF/OVMF_VARS_4M.fd "$W/vars.fd"; rm -f "$W/mon" "$W/tpm.sock"
  swtpm socket --tpm2 --tpmstate dir="$W/tpm" --ctrl type=unixio,path="$W/tpm.sock" --terminate --daemon
  qemu-system-x86_64 -machine q35,accel=$accel -cpu max -smp 2 -m 4096 -display none \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd -drive if=pflash,format=raw,file="$W/vars.fd" \
    -drive if=none,id=nv,format=raw,file="$NV",discard=unmap -device nvme,drive=nv,serial=INTERNAL1 \
    -chardev socket,id=tpmchar,path="$W/tpm.sock" -tpmdev emulator,id=tpm0,chardev=tpmchar -device tpm-crb,tpmdev=tpm0 \
    -vga none -device virtio-vga,edid=on,xres=2736,yres=1824 -nic user -serial file:"$1" -monitor unix:"$W/mon",server,nowait \
    -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.check.service=$unit" \
    -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.multi-user.target=$drop" &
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
    else: s.sendall(f"sendkey {a}\n".encode()); time.sleep(.4)
EOF
}
stop() { for _ in $(seq 1 40); do kill -0 "$QPID" 2>/dev/null || break; sleep 1; done; kill "$QPID" 2>/dev/null || true; wait "$QPID" 2>/dev/null || true; QPID=''; }

echo "== 加密、解鎖、更新"
boot "$LOG"
if wait_for "$LOG" LOCK-READY 420; then keys shot:lock 4 8 2 shot:lock-typing 9 1 3 ret || true; fi
if wait_for "$LOG" UNLOCK-SHOT 90; then keys shot:unlocked || true; fi
wait_for "$LOG" SCAN-READY 700 || true
stop
echo "raw_after $(python3 "$W/scan.py" "$NV")" >> "$LOG"
echo "== 安全晶片被重設，用復原金鑰"
rm -rf "$W/tpm"; mkdir "$W/tpm"
boot "$OUT/recover.txt"
wait_for "$OUT/recover.txt" VAULT-END 240 || true
kill "$QPID" 2>/dev/null || true; wait "$QPID" 2>/dev/null || true; QPID=''
for n in lock lock-typing unlocked; do if [ -s "$W/$n.ppm" ]; then pnmtopng "$W/$n.ppm" > "$OUT/vault-$n.png"; fi; done
tr -d '\r' < "$LOG" | sed -n '/^STEP 0/,$p' | grep -avE '^\[|^\s*$' | cut -c1-300 | head -170
tr -d '\r' < "$OUT/recover.txt" | sed -n '/^STEP/,$p' | grep -avE '^\[|^\s*$' | cut -c1-300 | head -60

bad=0
check() { grep -qE "^$2" <(tr -d '\r' < "$OUT/$1.txt") || { echo "沒有通過：$1 $2" >&2; bad=1; }; }
check vault 'raw_before TopSecretNet:[1-9][0-9]* hunter2-wifi-psk:[1-9][0-9]* PAIRKEY-9f3a:[1-9][0-9]* secret-letter:[1-9][0-9]* dear-diary-7c1:[1-9]'   # 確定真的找得到
for t in disk_before before untouched unmarked disk_untouched after disk_after erased noexec map locked disk_locked wrong_refused unlocked disk_unlocked \
  verify change verify_new update_clean unlock_new kept disk_kept; do check vault "$t=ok"; done
for t in refuse_files refuse_pin locked_hidden verify_old locked_new; do check vault "$t=no"; done
check vault 'setup \{"ok": true\}'
check vault 'CLEAN=yes'
check vault 'others=refused'
check vault 'journal_plain=0'
check vault 'journal_vault=[1-9]'
check vault 'STEP 2 slot=a b '
check vault 'STEP 3 slot=a b '
check vault 'confirmed=a a '
check vault 'raw_after TopSecretNet:0 hunter2-wifi-psk:0 PAIRKEY-9f3a:0 secret-letter:0 dear-diary-7c1:0 old-data-55e1:0'
check recover 'tpm_gone=refused'
check recover 'recover_wrong=no'
for t in recover recovered unlock_recovered final; do check recover "$t=ok"; done
exit $bad
