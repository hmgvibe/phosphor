#!/bin/bash
# 由 build.sh 在新系統裡面執行，不要直接在自己的電腦上執行。
set -Eeuo pipefail
trap 'echo "設定失敗：第 $LINENO 行" >&2' ERR
[ -f /stage/build.env ] || { echo "只能由 build.sh 執行" >&2; exit 1; }
# shellcheck disable=SC1091
. /stage/build.env
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8

# 設定檔。Windows 磁碟不保留權限，所以在這裡明確設定。
find /stage/overlay -type d -exec chmod 755 {} +
find /stage/overlay -type f -exec chmod 644 {} +
chmod 755 /stage/overlay/usr/local/bin/* /stage/overlay/usr/local/sbin/* \
  /stage/overlay/etc/kernel/postinst.d/* /stage/overlay/etc/kernel/postrm.d/* \
  /stage/overlay/etc/initramfs-tools/hooks/*
cp -r --preserve=mode /stage/overlay/. /

# 時區、語言、主機名稱
echo "$HOSTNAME_" > /etc/hostname
printf '127.0.0.1 localhost\n127.0.1.1 %s\n::1 localhost ip6-localhost\n' "$HOSTNAME_" > /etc/hosts
ln -sf "/usr/share/zoneinfo/$TIMEZONE" /etc/localtime
echo "$TIMEZONE" > /etc/timezone
printf 'en_US.UTF-8 UTF-8\n%s UTF-8\n' "$LOCALE" > /etc/locale.gen
locale-gen
echo "LANG=$LOCALE" > /etc/default/locale

# 磁碟：只掛載自己的兩個分割區
cat > /etc/fstab <<EOF
UUID=$ROOT_UUID / ext4 defaults,noatime,errors=remount-ro 0 1
UUID=${ESP_ID:0:4}-${ESP_ID:4:4} /boot/efi vfat umask=0077,noatime,nofail 0 2
EOF
echo "$ROOT_UUID" > /etc/surface-root-uuid

# 套件來源
keyring=$(ls /usr/share/keyrings/debian-archive-keyring.* | head -1)
rm -f /etc/apt/sources.list /etc/apt/sources.list.d/*
cat > /etc/apt/sources.list.d/debian.sources <<EOF
Types: deb
URIs: $MIRROR
Suites: $SUITE $SUITE-updates
Components: main non-free-firmware
Signed-By: $keyring

Types: deb
URIs: $SECURITY_MIRROR
Suites: $SUITE-security
Components: main non-free-firmware
Signed-By: $keyring
EOF
# backports 只用來裝新版 libcamera：0.4 沒有色彩校正，顏色會偏淡。優先度低，其他套件不受影響
cat > /etc/apt/sources.list.d/backports.sources <<EOF
Types: deb
URIs: $MIRROR
Suites: $SUITE-backports
Components: main
Signed-By: $keyring
EOF
install -m 644 /stage/linux-surface.gpg /usr/share/keyrings/linux-surface.gpg
cat > /etc/apt/sources.list.d/linux-surface.sources <<EOF
Types: deb
URIs: $SURFACE_REPO
Suites: release
Components: main
Architectures: amd64
Signed-By: /usr/share/keyrings/linux-surface.gpg
EOF
apt-get update
apt-get install -y --no-install-recommends linux-image-surface iptsd
apt-get install -y --no-install-recommends "gstreamer1.0-libcamera/$SUITE-backports" "libcamera-ipa/$SUITE-backports"

# Moonlight
mv /stage/moonlight /opt/moonlight
chown -R root:root /opt/moonlight
chmod -R u=rwX,go=rX /opt/moonlight

# 鏡頭驅動：用同版本的核心標頭編譯，做完移除編譯工具。平常不載入，見 modprobe.d/surface-camera.conf
k=$(basename "$(ls -d /lib/modules/*surface* | sort -V | tail -1)")
apt-get install -y --no-install-recommends gcc make libelf1t64 "linux-headers-$k"
make -C "/lib/modules/$k/build" M=/stage/camera -j"$(nproc)" modules
install -d "/lib/modules/$k/updates/surface-camera"
for m in intel-ipu6 intel-ipu6-isys ov5693 ov8865 dw9719; do
  strip --strip-debug "/stage/camera/$m.ko"
  install -m 644 "/stage/camera/$m.ko" "/lib/modules/$k/updates/surface-camera/"
done
# Intel 的韌體不能散布，所以不放進映像；第一次開鏡頭時由 surface-camera-load 從 Microsoft 下載
printf 'URL=%s\nCAB=%s\nFW=%s\n' "$CAMERA_CAB_URL" "$CAMERA_CAB_SHA256" "$CAMERA_FW_SHA256" > /etc/surface-camera-firmware
echo "$VERSION" > /etc/phosphor-version
apt-get purge -y gcc make "linux-headers-$k"
apt-get autoremove -y --purge
depmod "$k"

# 拼音輸入：先編譯好，第一次打字才不用等。只啟用一種輸入方式，每頁 8 個候選字
apt-get install -y --no-install-recommends librime-bin
tmp=$(mktemp -d)
rime=/usr/local/share/surface/rime
mkdir -p $rime
printf 'patch:\n  schema_list:\n    - schema: luna_pinyin\n  "menu/page_size": 8\n' > "$tmp/default.custom.yaml"
rime_deployer --build "$tmp" /usr/share/rime-data $rime
for f in /usr/share/rime-data/build/{luna_pinyin,stroke}.*.bin; do   # 套件已經編譯好的詞庫不會再產生一份
  [ ! -e "$f" ] || [ -e "$rime/${f##*/}" ] || ln -s "$f" "$rime/"
done
ls -lL $rime
rm -rf "$tmp"
apt-get purge -y librime-bin
apt-get autoremove -y --purge

# 開機程式：取出 Debian 簽署過的檔案，放在隨身碟通用路徑，不執行 grub-install
tmp=$(mktemp -d)
chmod 755 "$tmp"
(
  cd "$tmp"
  apt-get download shim-signed shim-helpers-amd64-signed grub-efi-amd64-signed linux-surface-secureboot-mok
  for d in ./*.deb; do dpkg-deb -x "$d" x; done
)
efi=/boot/efi/EFI
mkdir -p $efi/BOOT $efi/debian
cp "$tmp/x/usr/lib/shim/shimx64.efi.signed" $efi/BOOT/BOOTX64.EFI
cp "$tmp/x/usr/lib/shim/mmx64.efi.signed" $efi/BOOT/mmx64.efi
cp "$tmp/x/usr/lib/grub/x86_64-efi-signed/grubx64.efi.signed" $efi/BOOT/grubx64.efi
cp "$(find "$tmp/x" -name surface.cer | head -1)" /boot/efi/surface.cer
rm -rf "$tmp"
cat > $efi/debian/grub.cfg <<EOF
search --no-floppy --fs-uuid --set=root $ROOT_UUID
set prefix=(\$root)/boot/grub
configfile \$prefix/grub.cfg
EOF
cp $efi/debian/grub.cfg $efi/BOOT/grub.cfg

# 使用者：開機自動登入，沒有密碼可以登入
useradd -m -s /bin/bash -G video,render,input,audio,netdev,systemd-journal display
passwd -l display >/dev/null
passwd -l root >/dev/null
install -o display -g display -m 644 /usr/local/share/surface/bash_profile /home/display/.bash_profile
if [ -f /stage/authorized_keys ]; then
  install -d -m 700 /root/.ssh
  install -m 600 /stage/authorized_keys /root/.ssh/authorized_keys
  install -d -o display -g display -m 700 /home/display/.ssh
  install -o display -g display -m 600 /stage/authorized_keys /home/display/.ssh/authorized_keys
  sed -i 's/^#SSH# //' /etc/nftables.conf
  # 主機金鑰不能每支隨身碟都一樣，第一次開機才產生
  rm -f /etc/ssh/ssh_host_*
  systemctl enable surface-ssh-keys.service
else
  rm -f /etc/ssh/sshd_config.d/10-surface.conf /etc/systemd/system/surface-ssh-keys.service
fi

# 字型：overlay 的設定是在字型裝好之後才放進去的，要重建快取才會生效
fc-cache -f

# 開機服務
systemctl set-default multi-user.target
systemctl enable NetworkManager.service nftables.service systemd-timesyncd.service \
  thermald.service surface-grow-root.service surface-restore-settings.service \
  surface-update-auto.timer surface-update-confirm.service surface-disk.service surface-vault.socket surface-sensor.service
systemctl mask ksmbd.service   # 由 surface-disk 自己啟動，才能先掛載和設好防火牆
systemctl disable NetworkManager-wait-online.service || true
systemctl mask systemd-networkd.service sleep.target suspend.target hibernate.target hybrid-sleep.target

# 開機動畫：不等它結束就登入，交接方式見 phosphor-handover.service
systemctl mask plymouth-quit-wait.service
touch /home/display/.hushlogin

# 套用 initramfs 與開機選單
update-initramfs -u -k all
/usr/local/sbin/surface-update-grub

# 清理
apt-get clean
rm -rf /var/lib/apt/lists/* /var/log/*.log /var/log/apt/* /tmp/*
: > /etc/machine-id
rm -f /var/lib/dbus/machine-id /etc/resolv.conf
