#!/usr/bin/env bash
# 建置 Surface 顯示器系統的隨身碟映像。
# 在 Debian 或 Ubuntu（含 WSL2）上以 root 執行。只寫入映像檔，不碰任何實體磁碟。
#   sudo ./build.sh [--ssh-key 公鑰檔] [--out 資料夾]
set -Eeuo pipefail
trap 'echo "建置失敗：第 $LINENO 行" >&2' ERR

HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=config.env
. "$HERE/config.env"
OUT="$HERE/out"
SSH_KEY=

die() { echo "錯誤：$*" >&2; exit 1; }
say() { printf '\n==> %s\n' "$*"; }

while [ $# -gt 0 ]; do
  case $1 in
    --ssh-key) [ $# -ge 2 ] || die "--ssh-key 需要檔案"; SSH_KEY=$2; shift 2 ;;
    --out) [ $# -ge 2 ] || die "--out 需要資料夾"; OUT=$2; shift 2 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) die "不認得的參數：$1" ;;
  esac
done

[ "$(id -u)" = 0 ] || die "請用 sudo 執行"
[ "$(uname -m)" = x86_64 ] || die "只能在 x86_64 上建置"
if [ -n "$SSH_KEY" ]; then
  [ -r "$SSH_KEY" ] || die "讀不到 $SSH_KEY"
  grep -qE '^(ssh-|ecdsa-|sk-)' "$SSH_KEY" || die "$SSH_KEY 不是公鑰（不要給私鑰）"
fi

missing=()
for c in mmdebstrap curl gpg sfdisk mke2fs e2fsck mkfs.vfat mcopy uuidgen sha256sum git zstd; do
  command -v "$c" >/dev/null || missing+=("$c")
done
KEYRING=/usr/share/keyrings/debian-archive-keyring.gpg
[ -e "$KEYRING" ] || KEYRING=/usr/share/keyrings/debian-archive-keyring.pgp
[ -e "$KEYRING" ] || missing+=(debian-archive-keyring)
if [ ${#missing[@]} -gt 0 ]; then
  echo "缺少：${missing[*]}" >&2
  die "先執行：apt install mmdebstrap debian-archive-keyring curl gpg fdisk e2fsprogs dosfstools mtools uuid-runtime git zstd"
fi

# 暫存放在 Linux 檔案系統；Windows 磁碟（/mnt/c）存不了 Linux 權限。
WORK=$(mktemp -d /var/tmp/surface-os.XXXXXX)
cleanup() { rm -rf --one-file-system "$WORK"; }
trap cleanup EXIT
mkdir -p "$OUT" "$WORK/stage"
STAGE="$WORK/stage"

ROOT_UUID=$(uuidgen)
ESP_ID=$(od -An -N4 -tx4 /dev/urandom | tr -d ' ' | tr '[:lower:]' '[:upper:]')

say "下載並驗證 linux-surface 金鑰"
export GNUPGHOME="$WORK/gnupg"
mkdir -m 700 "$GNUPGHOME"
curl -fsSL --retry 3 "$SURFACE_KEY_URL" -o "$WORK/surface.asc"
fprs=$(gpg --batch --show-keys --with-colons "$WORK/surface.asc" | awk -F: '$1=="pub"{p=1;next} $1=="fpr"&&p{print $10;p=0}')
[ "$fprs" = "$SURFACE_KEY_FPR" ] || die "linux-surface 金鑰指紋不符：$fprs"
gpg --batch --dearmor -o "$STAGE/linux-surface.gpg" "$WORK/surface.asc"

say "下載並驗證 Moonlight $MOONLIGHT_VERSION"
img="$WORK/moonlight.AppImage"
curl -fL --retry 3 -o "$img" \
  "https://github.com/moonlight-stream/moonlight-qt/releases/download/v$MOONLIGHT_VERSION/Moonlight-$MOONLIGHT_VERSION-x86_64.AppImage"
echo "$MOONLIGHT_SHA256  $img" | sha256sum -c -
chmod +x "$img"
(cd "$WORK" && "$img" --appimage-extract >/dev/null)
[ -x "$WORK/squashfs-root/AppRun" ] || die "Moonlight 解開後找不到 AppRun"
mv "$WORK/squashfs-root" "$STAGE/moonlight"

say "下載並驗證鏡頭驅動"
git init -q "$WORK/camera"
git -C "$WORK/camera" fetch -q --depth 1 "$CAMERA_REPO" "$CAMERA_COMMIT"
[ "$(git -C "$WORK/camera" rev-parse FETCH_HEAD)" = "$CAMERA_COMMIT" ] || die "鏡頭驅動的版本不符"
git -C "$WORK/camera" checkout -q FETCH_HEAD
cp -r "$WORK/camera/dkms" "$STAGE/camera"
# libcamera 0.8 會優先選壓縮排列的 RAW（0.7 以前不會），這個驅動沒有測過那條路徑，Surface 上收不到畫面。
# 所以拿掉 8 個壓縮格式，讓它和以前一樣用未壓縮的
formats="$STAGE/camera/ipu6-isys-video.c"
[ "$(grep -cE 'V4L2_PIX_FMT_S[BGR]{4}1[02]P,' "$formats")" = 8 ] || die "鏡頭驅動的格式表和預期不同"
sed -i -E '/V4L2_PIX_FMT_S[BGR]{4}1[02]P,/,+1d' "$formats"

say "準備設定檔"
cp -r "$HERE/overlay" "$STAGE/overlay"
cp "$HERE/provision.sh" "$STAGE/provision.sh"
cat > "$STAGE/build.env" <<EOF
SUITE=$SUITE
MIRROR=$MIRROR
SECURITY_MIRROR=$SECURITY_MIRROR
SURFACE_REPO=$SURFACE_REPO
HOSTNAME_=$HOSTNAME_
TIMEZONE=$TIMEZONE
LOCALE=$LOCALE
ROOT_UUID=$ROOT_UUID
ESP_ID=$ESP_ID
VERSION=${VERSION:-0}
CAMERA_CAB_URL=$CAMERA_CAB_URL
CAMERA_CAB_SHA256=$CAMERA_CAB_SHA256
CAMERA_FW_SHA256=$CAMERA_FW_SHA256
EOF
if [ -n "$SSH_KEY" ]; then install -m 600 "$SSH_KEY" "$STAGE/authorized_keys"; fi

say "安裝 Debian $SUITE（需要下載約 1 GB）"
include=$(sed 's/#.*//' "$HERE/packages.txt" | xargs | tr ' ' ',')
[ -z "$SSH_KEY" ] || include+=,openssh-server
ROOT="$WORK/root"
comps=main,non-free-firmware
c=${comps//,/ }
# shellcheck disable=SC2016 # $1 由 mmdebstrap 的 shell 展開
mmdebstrap --mode=root --variant=minbase --format=directory \
  --components="$comps" --include="$include" \
  --aptopt='APT::Install-Recommends "false"' \
  --aptopt='Acquire::Retries "3"' \
  --dpkgopt='path-exclude=/usr/share/doc/*' \
  --dpkgopt='path-include=/usr/share/doc/*/copyright' \
  --dpkgopt='path-exclude=/usr/share/man/*' \
  --customize-hook='cp -r '"$STAGE"' "$1/stage"' \
  --customize-hook='chroot "$1" /bin/bash /stage/provision.sh' \
  --customize-hook='rm -rf "$1/stage"' \
  "$SUITE" "$ROOT" \
  "deb [signed-by=$KEYRING] $MIRROR $SUITE $c" \
  "deb [signed-by=$KEYRING] $MIRROR $SUITE-updates $c" \
  "deb [signed-by=$KEYRING] $SECURITY_MIRROR $SUITE-security $c"

say "檢查系統內容"
"$HERE/tests/check-rootfs.sh" "$ROOT"
used_mb=$(du -sxm "$ROOT" | cut -f1)
echo "系統占用 ${used_mb} MB"

say "建立開機分割區"
esp="$WORK/esp.img"
truncate -s "${ESP_MB}M" "$esp"
mkfs.vfat -F 32 -n SURFBOOT -i "$ESP_ID" "$esp" >/dev/null
mcopy -s -i "$esp" "$ROOT/boot/efi/EFI" ::/
mcopy -i "$esp" "$ROOT/boot/efi/surface.cer" ::/
# 設定的預留空間（256 KB），tools/add-settings.py 會在自己的電腦上填入，不會進到 GitHub
awk 'BEGIN{for(i=0;i<512;i++) printf "%-511s\n", sprintf("SURFACE-SETTINGS-SLOT %06d", i)}' > "$WORK/settings.tar"
mcopy -i "$esp" "$WORK/settings.tar" ::/
rm -rf "$ROOT/boot/efi/EFI" "$ROOT/boot/efi/surface.cer"

if [ "${VERSION:-0}" != 0 ]; then
  say "建立更新檔"
  pkg="phosphor-$VERSION.tar.zst"
  tar -C "$ROOT" --numeric-owner --xattrs --xattrs-include='*' --acls -cf - . | zstd -q -T0 -12 -f -o "$OUT/$pkg"
  printf '{"version": %s, "file": "%s", "size": %s, "sha256": "%s"}\n' "$VERSION" "$pkg" \
    "$(stat -c %s "$OUT/$pkg")" "$(sha256sum "$OUT/$pkg" | cut -d' ' -f1)" > "$OUT/update.json"
  cat "$OUT/update.json"
fi

say "建立系統分割區"
# 關掉兩個新功能，Debian 簽署過的 GRUB 才一定讀得到。
rootimg="$WORK/root.img"
root_mb=$((used_mb * 108 / 100 + ROOT_FREE_MB))
truncate -s "${root_mb}M" "$rootimg"
mke2fs -q -t ext4 -L surface-root -U "$ROOT_UUID" -m 1 \
  -O ^metadata_csum_seed,^orphan_file -d "$ROOT" "$rootimg"
e2fsck -fn "$rootimg" >/dev/null

say "組成映像"
final="$OUT/surface-display.img"
part="$OUT/surface-display.img.part"
truncate -s 0 "$part"
truncate -s "$((1 + ESP_MB + root_mb + 1))M" "$part"
sfdisk -q "$part" <<EOF
label: gpt
start=1MiB, size=${ESP_MB}MiB, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="esp"
start=$((1 + ESP_MB))MiB, size=${root_mb}MiB, type=4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709, name="surface-root"
EOF
dd if="$esp" of="$part" bs=1M seek=1 conv=notrunc,sparse status=none
dd if="$rootimg" of="$part" bs=1M seek=$((1 + ESP_MB)) conv=notrunc,sparse status=none
sfdisk -q --verify "$part"
mv -f "$part" "$final"
(cd "$OUT" && sha256sum surface-display.img > surface-display.img.sha256)

say "完成"
ls -lh "$final"
echo "系統占用 ${used_mb} MB，寫入隨身碟的方法見 README.md"
