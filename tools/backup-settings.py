#!/usr/bin/env python3
"""從隨身碟（或映像檔）唯讀取出設定，存成 tar。Windows 看不到 Linux 分割區，所以自己解析 ext4。
用法：backup-settings.py 來源 輸出.tar    來源例如 \\\\.\\PhysicalDrive1（需要系統管理員）或 surface-display.img
輸出含 Wi-Fi 密碼和配對金鑰，不要上傳或分享。"""
import io, struct, sys, tarfile, uuid

ROOT_TYPE = uuid.UUID("4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709")
# FILETYPE、RECOVER、EXTENTS、64BIT、FLEX_BG、CSUM_SEED；其他格式不認得就停手
KNOWN = 0x2 | 0x4 | 0x40 | 0x80 | 0x200 | 0x2000
HOME = "/home/display/.config"
MOONLIGHT = "Moonlight Game Streaming Project"


class Ext4:
    def __init__(self, f, base):
        self.f, self.base = f, base
        sb = self.read(1024, 1024)
        if struct.unpack_from("<H", sb, 0x38)[0] != 0xEF53:
            raise ValueError("不是 ext4")
        self.label = sb[0x78:0x88].rstrip(b"\0").decode()
        self.bs = 1024 << struct.unpack_from("<I", sb, 0x18)[0]
        self.first = struct.unpack_from("<I", sb, 0x14)[0]
        self.per_group = struct.unpack_from("<I", sb, 0x28)[0]
        self.isize = struct.unpack_from("<H", sb, 0x58)[0]
        flags = struct.unpack_from("<I", sb, 0x60)[0]
        if flags & ~KNOWN:
            raise ValueError(f"不支援的 ext4 功能：{flags & ~KNOWN:#x}")
        self.dirty = bool(flags & 0x4)
        self.wide = bool(flags & 0x80)
        self.dsize = struct.unpack_from("<H", sb, 0xFE)[0] if self.wide else 32

    def read(self, pos, n):
        """實體磁碟只能從 4096 的倍數讀取。"""
        pos += self.base
        start, end = pos // 4096 * 4096, -(-(pos + n) // 4096) * 4096
        self.f.seek(start)
        data = b""
        while len(data) < end - start:
            part = self.f.read(end - start - len(data))
            if not part:
                break
            data += part
        data = data[pos - start:pos - start + n]
        if len(data) != n:
            raise ValueError("讀取不完整")
        return data

    def inode(self, n):
        group, i = divmod(n - 1, self.per_group)
        d = self.read((self.first + 1) * self.bs + group * self.dsize, self.dsize)
        table = struct.unpack_from("<I", d, 8)[0]
        if self.wide:
            table |= struct.unpack_from("<I", d, 0x28)[0] << 32
        return self.read(table * self.bs + i * self.isize, self.isize)

    def extents(self, node):
        magic, count, _, depth = struct.unpack_from("<4H", node)
        if magic != 0xF30A:
            raise ValueError("檔案格式不支援")
        for i in range(count):
            at = 12 + i * 12
            if depth:
                _, lo, hi = struct.unpack_from("<IIH", node, at)
                yield from self.extents(self.read((hi << 32 | lo) * self.bs, self.bs))
            else:
                block, length, hi, lo = struct.unpack_from("<IHHI", node, at)
                if length <= 32768:  # 更大的值代表保留但還沒寫入，內容是 0
                    yield block, length, hi << 32 | lo

    def data(self, ino):
        size = struct.unpack_from("<I", ino, 4)[0] | struct.unpack_from("<I", ino, 0x6C)[0] << 32
        if size > 16 << 20:
            raise ValueError("檔案太大，不像設定檔")
        out = bytearray(-(-size // self.bs) * self.bs)
        for block, length, start in self.extents(ino[0x28:0x64]):
            if block * self.bs < len(out):
                out[block * self.bs:(block + length) * self.bs] = self.read(start * self.bs, length * self.bs)
        return bytes(out[:size])

    def listdir(self, ino):
        d, at, out = self.data(ino), 0, {}
        while at < len(d):
            n, size, name, kind = struct.unpack_from("<IHBB", d, at)
            if size < 8:
                raise ValueError("目錄內容損壞")
            if n and kind != 0xDE:
                out[d[at + 8:at + 8 + name].decode("utf-8", "replace")] = n
            at += size
        return out

    def find(self, path):
        """回傳 inode，不存在就回傳 None。"""
        n = 2
        for part in filter(None, path.split("/")):
            ino = self.inode(n)
            if struct.unpack_from("<H", ino)[0] & 0xF000 != 0x4000:
                return None
            n = self.listdir(ino).get(part)
            if not n:
                return None
        return self.inode(n)


def root_offset(f):
    """從 GPT 找系統分割區。"""
    f.seek(0)
    head = f.read(1 << 20)
    if head[512:520] != b"EFI PART":
        raise ValueError("不是 GPT 磁碟")
    first, count, size = struct.unpack_from("<QII", head, 512 + 72)
    for i in range(count):
        e = head[first * 512 + i * size:][:size]
        if len(e) >= 48 and uuid.UUID(bytes_le=e[:16]) == ROOT_TYPE:
            return struct.unpack_from("<Q", e, 32)[0] * 512
    raise ValueError("找不到系統分割區")


def collect(fs):
    """回傳 {tar 裡的名稱: 內容}。只拿這些，其他檔案都不讀。"""
    found = {}
    wifi = fs.find("/etc/NetworkManager/system-connections")
    for name, n in (fs.listdir(wifi) if wifi else {}).items():
        if name.endswith(".nmconnection"):
            found["wifi/" + name] = fs.data(fs.inode(n))
    for name in ("host", "quality", "auto", "camera", "camera-share", "camera-onvif"):
        ino = fs.find(f"{HOME}/surface-display/{name}")
        if ino:
            found["display/" + name] = fs.data(ino)
    ino = fs.find(f"{HOME}/{MOONLIGHT}/Moonlight.conf")
    if ino:
        found["moonlight/Moonlight.conf"] = fs.data(ino)
    return found


def main(source, target):
    with open(source, "rb", buffering=0) as f:
        fs = Ext4(f, root_offset(f))
        if fs.label != "surface-root":
            raise ValueError("這不是 Surface 顯示器系統的隨身碟")
        found = collect(fs)
    print("上次沒有正常關機" if fs.dirty else "上次正常關機")
    print(f"Wi-Fi {sum(n.startswith('wifi/') for n in found)} 個")
    for name in ("display/host", "display/quality", "display/auto", "moonlight/Moonlight.conf"):
        print(name, f"{len(found[name])} 位元組" if name in found else "沒有")
    if not found:
        raise ValueError("沒有找到任何設定")
    with tarfile.open(target, "w", format=tarfile.USTAR_FORMAT if all(n.isascii() for n in found) else tarfile.GNU_FORMAT) as t:
        for name, data in found.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o600
            t.addfile(info, io.BytesIO(data))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, struct.error) as e:
        print(f"失敗：{e}")
        sys.exit(1)
