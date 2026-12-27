#!/usr/bin/env python3
"""開機時連續截圖，確認動畫有出現、沒有文字漏出來。由 boot-test.sh 執行。
用法：watch-splash.py QEMU監控socket 序列埠紀錄 final.ppm 暫存資料夾"""
import os, shutil, socket, sys, time

INK, BG = (0xE8, 0xEC, 0xF0), (0x10, 0x14, 0x18)


def load(path):
    with open(path, "rb") as f:
        if f.readline().strip() != b"P6":
            raise ValueError("不是 PPM")
        w, h = map(int, f.readline().split())
        f.readline()
        d = f.read()
    if len(d) != w * h * 3:
        raise ValueError("截圖不完整")
    return w, h, d


def near(p, c):
    return all(abs(a - b) <= 8 for a, b in zip(p, c))


def ink_points(final):
    """最後一張圖裡，名字筆畫上的取樣點（相對於中央）。"""
    w, h, d = final
    return [(i % w - w // 2, i // w - h // 2) for i in range(0, w * h, 7) if near(d[3 * i:3 * i + 3], INK)]


def judge(frame, points, final):
    """回傳 (名字顯示的比例, 動畫範圍外有沒有亮點)。"""
    w, h, d = frame
    at = lambda x, y: d[3 * (y * w + x):3 * (y * w + x) + 3]
    hit = sum(near(at(w // 2 + x, h // 2 + y), INK) for x, y in points) / len(points)
    bx, by = final[0] // 2, final[1] // 2
    lit = [(i % w, i // w) for i in range(0, w * h, 13) if max(d[3 * i:3 * i + 3]) > 0x50
           and (abs(i % w - w // 2) > bx or abs(i // w - h // 2) > by)]
    # 虛擬機有模擬滑鼠，Sway 一啟動就畫出游標；Surface 沒接滑鼠就沒有。只有游標大小的亮點不算
    out = any(max(v) - min(v) > 48 for v in zip(*lit))
    return hit, out


def main(mon, serial, final_path, tmp):
    final = load(final_path)
    points = ink_points(final)
    s = socket.socket(socket.AF_UNIX)
    s.connect(mon)
    s.settimeout(10)
    def reply():
        got = b""
        while not got.endswith(b"(qemu) "):
            got += s.recv(4096)
    reply()
    shot, begin, seen, full, dirty = os.path.join(tmp, "boot.ppm"), time.time(), [], 0, 0
    while time.time() - begin < 90:
        s.sendall(f"screendump {shot}\n".encode())
        reply()
        try:
            hit, out = judge(load(shot), points, final)
        except (OSError, ValueError, IndexError) as e:
            hit, out = 0, str(e)
        seen.append(f"{time.time() - begin:.1f}s {hit:.0%}{' 有其他內容' if out else ''}")
        if hit > .95:
            full += 1
            dirty += bool(out)
            if full == 1:
                shutil.copy(shot, os.path.join(tmp, "splash.ppm"))
            if out and dirty == 1:
                shutil.copy(shot, os.path.join(tmp, "splash-dirty.ppm"))   # 留下來看混進了什麼
        elif full and hit < .1 and not os.path.exists(os.path.join(tmp, "splash-gap.ppm")):
            shutil.copy(shot, os.path.join(tmp, "splash-gap.ppm"))         # 動畫中途消失的那一張
        with open(serial, "rb") as f:
            if b"SMOKE-BEGIN" in f.read() or (full and hit < .1 and out is True):
                break       # 動畫已經換成主畫面
        time.sleep(.2)
    print("開機畫面（名字顯示的比例）：", "，".join(seen))
    print(f"完整的名字出現 {full} 次，其中 {dirty} 次混入文字")
    return 0 if full >= 2 and not dirty else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
