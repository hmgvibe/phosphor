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


mon, qmp = link(MON), link(QMP)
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
    click(x0 + kb.PAD + (col + width / 2) * cell - kb.GAP / 2,
          y0 + kb.PAD + kb.HEAD + kb.GAP + row * (kb.KEY + kb.GAP) + kb.KEY / 2)


reach("READY", 150)
# 主畫面 → 菜單 → 瀏覽器（第四格）→ 安裝
for key in ("shift-tab", "shift-tab", "ret"):
    hmp("sendkey " + key)
time.sleep(2)
shot("menu")
for key in ("tab", "tab", "tab", "ret"):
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
click(1368, 800, 2.5)     # 輸入框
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
click(400, 400)           # 鍵盤還開著時，網頁其他地方要點得到
reach("outside=", 40)
shot("outside")
reach("BROWSER-END", 90)
