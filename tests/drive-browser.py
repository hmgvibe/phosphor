"""browser-test.sh 用：依照虛擬機的進度按鍵、點滑鼠和截圖。
用法：drive-browser.py monitor qmp 紀錄檔 截圖資料夾"""
import importlib.machinery
import importlib.util
import json
import os
import socket
import sys
import time

MON, QMP, LOG, OUT = sys.argv[1:5]
WIDTH, HEIGHT = 2736, 1824
sys.dont_write_bytecode = True
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../overlay/usr/local/bin/surface-keyboard")
loader = importlib.machinery.SourceFileLoader("kb", path)
kb = importlib.util.module_from_spec(importlib.util.spec_from_loader("kb", loader))
loader.exec_module(kb)


def link(where):
    for _ in range(100):
        try:
            s = socket.socket(socket.AF_UNIX)
            s.connect(where)
            return s
        except OSError:
            time.sleep(.1)
    sys.exit("連不上虛擬機")


mon, qmp, finger = link(MON), link(QMP), link(OUT + "/touch")
time.sleep(.5)


def ask(**what):
    qmp.sendall(json.dumps(what).encode() + b"\n")
    time.sleep(.02)


ask(execute="qmp_capabilities")


def hmp(command, wait=.6):
    mon.sendall(command.encode() + b"\n")
    time.sleep(wait)


def shot(name):
    hmp(f"screendump {OUT}/{name}.ppm", 2)


def click(x, y, wait=.35):
    ask(execute="input-send-event", arguments={"events": [
        {"type": "abs", "data": {"axis": a, "value": int(v * 32767 / size)}} for a, v, size in (("x", x, WIDTH), ("y", y, HEIGHT))]})
    time.sleep(.08)
    for down in (True, False):
        ask(execute="input-send-event", arguments={"events": [{"type": "btn", "data": {"button": "left", "down": down}}]})
        time.sleep(.08)
    time.sleep(wait)


def touch(x, y, wait=.35):
    """用手指點一下。座標送給虛擬機裡的假觸控螢幕（browser-test.sh 的 touch.py）。"""
    finger.sendall(f"{int(x)} {int(y)}\n".encode())
    time.sleep(.16 + wait)


def swipe(x0, y0, x1, y1):
    finger.sendall(f"{int(x0)} {int(y0)} {int(x1)} {int(y1)}\n".encode())
    time.sleep(1.5)


press = [click]     # 目前用滑鼠還是手指
# 主畫面和各頁的按鈕，座標用 tools/preview-ui.py 的預覽量出來
MENU, FILES, CHECK, TERMINAL = (2428, 144), (1277, 996), (1277, 1499), (2493, 1416)
SECOND, FIRST_FILE, ACTION = (1277, 460), (559, 336), (2216, 1588)     # 第二個位置、第一個檔案、面板最下面的按鈕
TALL, WIDE = (2216, 1606), (WIDTH - 2542, 1068)           # 「直放」；直放時的「橫放」在 (1068, 2542)，換算成沒有轉向的座標


def reach(text, limit):
    for _ in range(limit * 2):
        try:
            with open(LOG, "rb") as f:
                if text.encode() in f.read():
                    return
        except OSError:
            pass
        time.sleep(.5)
    shot("stuck")
    sys.exit(f"等不到 {text}")


def tap(name):
    """點懸浮鍵盤上的按鍵。"""
    x0, y0 = kb.read_place("", WIDTH, HEIGHT)
    cell = (kb.WIDTH - 2 * kb.PAD - 19 * kb.GAP) / 20 + kb.GAP
    col, row, width = next(k[1:] for k in kb.key_layout(True) if k[0] == name)
    press[0](x0 + kb.PAD + (col + width / 2) * cell - kb.GAP / 2,
             y0 + kb.PAD + kb.HEAD + kb.GAP + row * (kb.KEY + kb.GAP) + kb.KEY / 2)


reach("READY", 150)
# 主畫面 → 菜單 → 瀏覽器（第三格）→ 安裝
for key in ("shift-tab", "shift-tab", "ret"):
    hmp("sendkey " + key)
time.sleep(2)
shot("menu")
for key in ("tab", "tab", "ret"):
    hmp("sendkey " + key)
time.sleep(2)
shot("page")
hmp("sendkey ret", 4)
shot("installing")
reach("INSTALLED", 260)
time.sleep(3)
shot("installed")
hmp("sendkey ret")      # 打開瀏覽器
reach("START-PAGE", 90)
shot("start")
hmp("system_powerdown")   # 短按電源鍵
reach("TEST-PAGE", 130)
time.sleep(1)
press[0] = touch          # 從這裡開始都用手指
touch(1368, 800, 2.5)     # 輸入框
shot("keyboard")
for ch in "nihao":
    tap(ch)
shot("candidates")
tap("space")
reach("CHINESE", 45)
tap("lang")
tap("a")
tap("shift")
tap("b")
tap("c")
tap("delete")
reach("english=", 45)
shot("typed")
touch(400, 400)           # 鍵盤還開著時，網頁其他地方要點得到
reach("outside=", 40)
shot("outside")
swipe(500, 450, 2300, 450)   # 單指往右滑：上一頁
reach("swipe=", 40)
shot("swiped")
reach("FILES", 90)
time.sleep(1)
touch(*MENU, 2)
touch(*FILES, 2)
shot("files")
hmp("device_add usb-storage,drive=stick,id=stick")   # 插上隨身碟
reach("STICK", 60)
time.sleep(4)
shot("stick")
touch(*SECOND, 2)         # 隨身碟
touch(*FIRST_FILE, 1)
shot("picked")
touch(*FIRST_FILE, 1)     # 取消選取，面板才會變回新資料夾
touch(*ACTION, 3)         # 新資料夾
shot("name")
tap("lang")               # 前面最後用的是英文，換回中文再換回來，確認兩種都行
tap("lang")
for ch in "ab":
    tap(ch)
shot("named")
tap("ok")
reach("COPIED", 90)
time.sleep(1)
shot("folder")
hmp("system_powerdown", 2)   # 電源鍵回主畫面，再進檔案頁安全退出
touch(*MENU, 2)
touch(*FILES, 4)
touch(*ACTION, 2)
reach("EJECTED", 60)
time.sleep(3)
shot("ejected")
hmp("system_powerdown", 3)
touch(*MENU, 2)
shot("menu2")
touch(*CHECK, 3)
shot("check")
touch(*TERMINAL, 1)
shot("opening")
reach("TERMINAL", 60)
for ch in "touch":
    tap(ch)
tap("space")
for ch in "xy":
    tap(ch)
tap("ok")
reach("TYPED", 60)
shot("terminal")
hmp("system_powerdown")
reach("ROTATE", 120)
touch(*MENU, 2)
touch(*TALL, 1)
reach("TALL", 50)
shot("tall")              # 截圖是螢幕本身的方向，所以看起來是躺著的
touch(*WIDE, 1)
reach("ROTATED", 60)
shot("wide")
reach("BROWSER-END", 60)
