#!/usr/bin/env bash
# 建置後檢查：確認系統裡該有的東西都在。用法：check-rootfs.sh 系統資料夾
set -uo pipefail
R=${1:?需要系統資料夾}
fail=0
need() { if [ -e "$R/$1" ]; then echo "  有 $1"; else echo "  缺 $1" >&2; fail=1; fi; }

for f in \
  boot/grub/grub.cfg boot/efi/EFI/BOOT/BOOTX64.EFI boot/efi/EFI/BOOT/grubx64.efi \
  boot/efi/EFI/BOOT/mmx64.efi boot/efi/EFI/debian/grub.cfg boot/efi/surface.cer \
  opt/moonlight/AppRun opt/moonlight/usr/bin/moonlight usr/bin/sway usr/bin/Xwayland usr/bin/nmcli \
  usr/bin/vainfo usr/bin/python3 usr/bin/brightnessctl usr/bin/swayidle usr/sbin/nft usr/sbin/sfdisk \
  usr/lib/x86_64-linux-gnu/dri/iHD_drv_video.so \
  usr/lib/x86_64-linux-gnu/girepository-1.0/Gtk-4.0.typelib \
  usr/local/bin/surface-ui usr/local/bin/surface-session usr/local/bin/surface-check \
  usr/local/bin/surface-brightness usr/bin/swaybg usr/share/plymouth/themes/phosphor/final.png usr/local/share/surface/{logo,settings,power}.png \
  usr/local/sbin/surface-install usr/local/sbin/surface-slot usr/local/sbin/surface-update usr/bin/zstd usr/sbin/mkfs.vfat usr/bin/efibootmgr \
  home/display/.bash_profile etc/surface-root-uuid; do need "$f"; done

ls "$R"/boot/vmlinuz-*surface* >/dev/null 2>&1 || { echo "  缺 surface 核心" >&2; fail=1; }
for m in intel-ipu6 intel-ipu6-isys ov5693 ov8865 dw9719; do
  ls "$R"/lib/modules/*surface*/updates/surface-camera/$m.ko >/dev/null 2>&1 || { echo "  缺鏡頭驅動 $m" >&2; fail=1; }
done
# 絕對路徑的連結從映像外面看會是斷的，所以只看連結本身
[ "$(readlink "$R/etc/systemd/system/plymouth-quit-wait.service")" = /dev/null ] || { echo "  plymouth-quit-wait 沒有停用，登入會卡住" >&2; fail=1; }
for u in surface-restore-settings surface-grow-root surface-disk; do
  [ -L "$R/etc/systemd/system/multi-user.target.wants/$u.service" ] || { echo "  沒有啟用 $u" >&2; fail=1; }
done
[ ! -e "$R/lib/firmware/intel/ipu/ipu4p_fw.bin" ] || { echo "  Intel 的鏡頭韌體不能放進公開的映像" >&2; fail=1; }
need etc/surface-camera-firmware
need usr/bin/cabextract
need usr/local/sbin/surface-disk
need usr/sbin/ksmbd.mountd
ls "$R"/lib/modules/*surface*/kernel/fs/smb/server/ksmbd.ko* >/dev/null 2>&1 || { echo "  缺 ksmbd 核心模組" >&2; fail=1; }
need etc/phosphor-version
# 瀏覽器不預裝，但它需要的共用元件、懸浮鍵盤和聲音要在
for f in usr/local/bin/surface-browser usr/local/bin/surface-keyboard usr/local/bin/surface-volume \
  etc/firefox/policies/policies.json etc/brave/policies/managed/phosphor.json usr/local/share/surface/no-av1/manifest.json usr/local/share/surface/no-av1/no-av1.js usr/lib/x86_64-linux-gnu/libnss3.so etc/tmpfiles.d/phosphor-cpu.conf usr/bin/wpctl usr/bin/pipewire-pulse \
  usr/lib/x86_64-linux-gnu/{librime.so.1,libgtk-3.so.0,libasound.so.2,libavcodec.so.61} \
  usr/local/share/surface/rime/{default.yaml,luna_pinyin.schema.yaml}; do need "$f"; done
# 開機 PIN 與加密。這個檔案一存在就代表已經加密，映像裡不能有
for f in usr/local/sbin/surface-vault usr/bin/systemd-cryptsetup usr/bin/systemd-cryptenroll usr/sbin/cryptsetup \
  usr/lib/x86_64-linux-gnu/{libtss2-esys.so.0,libtss2-rc.so.0,libtss2-mu.so.0,libtss2-tcti-device.so.0}; do need "$f"; done
[ -L "$R/etc/systemd/system/sockets.target.wants/surface-vault.socket" ] || { echo "  沒有啟用 surface-vault.socket" >&2; fail=1; }
ls "$R"/lib/modules/*surface*/kernel/drivers/md/dm-crypt.ko* >/dev/null 2>&1 || { echo "  缺加密的核心模組" >&2; fail=1; }
[ ! -e "$R/etc/phosphor-vault" ] || { echo "  映像不能標示成已加密" >&2; fail=1; }
# 螢幕方向與圖示
for f in usr/local/bin/surface-rotate usr/local/sbin/surface-sensor etc/systemd/system/surface-sensor.service \
  usr/local/share/surface/{back,wifi,host,browser,folder,file,camera,check,download,disk,usb,settings,power,logo}.png; do need "$f"; done
[ -L "$R/etc/systemd/system/multi-user.target.wants/surface-sensor.service" ] || { echo "  沒有啟用 surface-sensor.service" >&2; fail=1; }
# 檔案頁和終端機
for f in usr/bin/foot usr/bin/tmux etc/xdg/foot/phosphor.ini etc/phosphor-tmux.conf usr/local/bin/surface-terminal \
  usr/local/sbin/surface-usb usr/local/share/surface/files.py usr/local/share/surface/phosphor/{core,widgets,app,home,link,network,system,storage,camera,floats,selfcheck,vault,screen}.py usr/local/share/surface/phosphor/style.css etc/systemd/system/surface-usb-{mount,eject}.service; do need "$f"; done
for m in exfat/exfat ntfs3/ntfs3; do
  ls "$R"/lib/modules/*surface*/kernel/fs/$m.ko* >/dev/null 2>&1 || { echo "  缺隨身碟格式的核心模組 $m" >&2; fail=1; }
done
for f in table prism reverse; do
  [ -e "$R/usr/local/share/surface/rime/luna_pinyin.$f.bin" ] || [ -L "$R/usr/local/share/surface/rime/luna_pinyin.$f.bin" ] ||
    { echo "  缺拼音詞庫 $f" >&2; fail=1; }
done
for f in usr/lib/firefox-esr usr/lib/firefox home/display/.local/share/phosphor; do
  [ ! -e "$R/$f" ] || { echo "  瀏覽器不應該預裝：$f" >&2; fail=1; }
done
# 驅動只能提供未壓縮的 RAW（BG10），不能有壓縮的（pBAA、pGAA、pgAA、pRAA），原因見 build.sh
isys=$(ls "$R"/lib/modules/*surface*/updates/surface-camera/intel-ipu6-isys.ko)
if ! grep -qa BG10 "$isys" || grep -qaE 'pBAA|pGAA|pgAA|pRAA' "$isys"; then echo "  鏡頭驅動的影像格式不對" >&2; fail=1; fi
need usr/lib/x86_64-linux-gnu/gstreamer-1.0/libgstlibcamera.so
need usr/lib/x86_64-linux-gnu/libcamera/ipa/ipa_softisp.so   # 0.8 以後的位置；色彩設定檔也要放在 ipa/softisp
need usr/share/libcamera/ipa/softisp/ov5693.yaml
need usr/lib/x86_64-linux-gnu/gstreamer-1.0/libgstx264.so
need usr/lib/x86_64-linux-gnu/girepository-1.0/GstApp-1.0.typelib
need usr/local/bin/surface-camera-share
need usr/lib/x86_64-linux-gnu/girepository-1.0/Gtk4LayerShell-1.0.typelib
need usr/lib/x86_64-linux-gnu/libgtk4-layer-shell.so.0
if [ -e "$R/usr/bin/gcc" ] || ls -d "$R"/usr/src/linux-headers-* >/dev/null 2>&1; then echo "  編譯工具沒有移除乾淨" >&2; fail=1; fi
for k in "$R"/boot/vmlinuz-*; do
  v=${k##*/vmlinuz-}
  need "boot/initrd.img-$v"
  grep -q "vmlinuz-$v " "$R/boot/grub/grub.cfg" || { echo "  開機選單缺 $v" >&2; fail=1; }
done
# 開機檔要有動畫，而且不能帶進大字型和顯示卡驅動，否則從隨身碟載入會變慢
for i in "$R"/boot/initrd.img-*; do
  v=/boot/${i##*/}
  list=$(chroot "$R" lsinitramfs "$v")
  for f in themes/phosphor/phosphor.script plymouth/script.so renderers/drm.so sbin/plymouthd; do
    grep -q "$f\$" <<< "$list" || { echo "  $v 缺 $f" >&2; fail=1; }
  done
  extra=$(grep -E '\.(ttc|otf|ttf)$|drivers/gpu/drm/.*\.ko|firmware/(i915|xe)/' <<< "$list" | sed -n 1,3p)
  [ -z "$extra" ] || { echo "  $v 有不需要的檔案：$extra" >&2; fail=1; }
  echo "  $v $(du -m "$i" | cut -f1) MB"
done
first=$(grep -m1 '^menuentry' "$R/boot/grub/grub.cfg")
case $first in *surface*) ;; *) echo "  預設核心不是 surface：$first" >&2; fail=1 ;; esac
grep -q "$(cat "$R/etc/surface-root-uuid")" "$R/etc/fstab" || { echo "  fstab 的 UUID 不符" >&2; fail=1; }
[ -s "$R/etc/phosphor-update.pub" ] && [ -x "$R/usr/bin/openssl" ] || { echo "  沒有更新簽章的公鑰或 openssl；先執行 python tools/sign-release.py init" >&2; fail=1; }
[ -x "$R/usr/local/bin/surface-ui" ] || { echo "  surface-ui 不能執行" >&2; fail=1; }
missing=$(chroot "$R" ldd /opt/moonlight/usr/bin/moonlight 2>/dev/null | grep 'not found')
[ -z "$missing" ] || { echo "  Moonlight 缺函式庫：$missing" >&2; fail=1; }
grep -qrs backlight "$R/usr/lib/udev/rules.d/"*brightness* || { echo "  缺調整亮度的權限規則" >&2; fail=1; }
grep -qr 'SDL dummy audio driver' "$R/opt/moonlight/usr" || { echo "  Moonlight 的 SDL 沒有無聲輸出" >&2; fail=1; }
# 有些建置環境的核心沒有 nftables，所以只警告
chroot "$R" nft -c -f /etc/nftables.conf || echo "  警告：無法檢查防火牆設定，請看上一行原因" >&2
awk -F: '$2 !~ /^[!*]/ {print "  帳號 " $1 " 沒有鎖住密碼"; bad=1} END {exit bad}' "$R/etc/shadow" || fail=1
exit $fail
