#!/usr/bin/env python3
"""把備份的設定放進映像，第一次開機時自動還原。
用法：add-settings.py 映像.img.xz 設定.tar 輸出.img
      add-settings.py 映像.img 設定.tar            （直接改這個檔案）
做好的映像含 Wi-Fi 密碼和配對金鑰，只留在自己的電腦，不要上傳或分享。"""
import lzma, os, shutil, sys, tarfile

SLOT, SECTORS = b"SURFACE-SETTINGS-SLOT ", 512
ESP_END = 300 << 20  # 預留檔在最前面的開機分割區，不用找整個映像


def find_slot(f):
    """找 build.sh 預留的檔案；每個磁區都有編號，連續才算數。"""
    f.seek(0)
    head = f.read(ESP_END)
    first = b"%-511s\n" % (SLOT + b"000000")
    want = b"".join(b"%-511s\n" % (SLOT + b"%06d" % i) for i in range(SECTORS))
    at = head.find(first)
    if at < 0 or at % 512 or head[at:at + len(want)] != want or head.find(first, at + 1) >= 0:
        raise ValueError("映像裡沒有可用的設定預留空間（build-11 和更早的版本不支援）")
    return at


def main(image, settings, target=None):
    with tarfile.open(settings) as t:
        names = t.getnames()
    with open(settings, "rb") as f:
        data = f.read()
    if not names or len(data) > SECTORS * 512:
        raise ValueError("設定檔是空的或太大")
    work = target + ".part" if target else image
    if target:
        with (lzma.open if image.endswith(".xz") else open)(image, "rb") as a, open(work, "wb") as b:
            shutil.copyfileobj(a, b, 1 << 22)
    with open(work, "r+b") as f:
        at = find_slot(f)
        f.seek(at)
        f.write(data.ljust(SECTORS * 512, b"\0"))
    if target:
        os.replace(work, target)
    print(f"已放進 {len(names)} 個設定檔")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, lzma.LZMAError, tarfile.TarError) as e:
        print(f"失敗：{e}")
        sys.exit(1)
