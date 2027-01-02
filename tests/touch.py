"""假的觸控螢幕，虛擬機測試用。以管理員執行：touch.py 來源。來源每一行是座標：兩個數字是點一下，四個是從一處滑到另一處。"""
import fcntl
import struct
import sys
import time

SYN, KEY, ABS = 0, 1, 3
ui = open("/dev/uinput", "wb", buffering=0)
for request, value in ((0x40045564, KEY), (0x40045564, ABS), (0x40045565, 0x14a), (0x4004556e, 1)):   # 種類、BTN_TOUCH、直接觸控
    fcntl.ioctl(ui, request, value)
for code, top, res in ((0, 2735, 10), (1, 1823, 10), (0x2f, 9, 0), (0x35, 2735, 10), (0x36, 1823, 10), (0x39, 65535, 0)):
    fcntl.ioctl(ui, 0x40045567, code)
    fcntl.ioctl(ui, 0x401c5504, struct.pack("HHiiiiii", code, 0, 0, 0, top, 0, 0, res))
fcntl.ioctl(ui, 0x405c5503, struct.pack("HHHH80sI", 3, 1, 1, 1, b"Test touchscreen", 0))
fcntl.ioctl(ui, 0x5501)
def send(*events):
    ui.write(b"".join(struct.pack("llHHi", 0, 0, *e) for e in (*events, (SYN, 0, 0))))
track = 0
print("ready", flush=True)
for line in open(sys.argv[1]):
    x, y, *end = map(int, line.split())
    track += 1
    send((ABS, 0x2f, 0), (ABS, 0x39, track), (ABS, 0x35, x), (ABS, 0x36, y), (KEY, 0x14a, 1), (ABS, 0, x), (ABS, 1, y))
    time.sleep(.07)
    for i in range(1, 31) if end else ():
        px, py = x + (end[0] - x) * i // 30, y + (end[1] - y) * i // 30
        send((ABS, 0x35, px), (ABS, 0x36, py), (ABS, 0, px), (ABS, 1, py))
        time.sleep(.016)
    send((ABS, 0x39, -1), (KEY, 0x14a, 0))
