#!/usr/bin/env python3
"""打包好的連接助手真的跑起來，連到 Surface 端的 peer.py，收到的資料交給 mate.py，確認兩邊的格式一致。
系統匣會出現圖示約 15 秒。用法：app-test.py PhosphorLink.exe"""
import importlib.util
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import tempfile
import time
import types

ROOT = pathlib.Path(__file__).resolve().parents[2]
UI = ROOT / "overlay/usr/local/share/surface/phosphor"
EXE = next((ROOT / "helper/tests/bin").rglob("Tests.exe"))
if not shutil.which("openssl"):
    os.environ["PATH"] += os.pathsep + r"C:\Program Files\Git\usr\bin" + os.pathsep + r"C:\Program Files\Git\mingw64\bin"
sys.dont_write_bytecode = True
sys.modules["phosphor"] = package = types.ModuleType("phosphor")
package.__path__ = [str(UI)]
for name in ("core", "peer", "mate"):
    spec = importlib.util.spec_from_file_location("phosphor." + name, UI / (name + ".py"))
    module = sys.modules["phosphor." + name] = importlib.util.module_from_spec(spec)
    setattr(package, name, module)
    spec.loader.exec_module(module)

tmp, events = pathlib.Path(tempfile.mkdtemp(prefix="phosphor-app-")), queue.Queue()
surface = package.peer.Peer(str(tmp / "surface"), lambda kind, body: events.put((kind, body)))      # 正式的連接埠
mate, seen, app = package.mate.Mate(str(tmp / "book.json")), set(), None


def listen(seconds, done):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not done():
        try:
            kind, body = events.get(timeout=.2)
        except queue.Empty:
            continue
        seen.add(kind)
        if kind == "code":
            surface.pair_answer(True)
        elif kind not in ("paired", "pair-failed"):
            mate.hear(kind, body, time.monotonic())
    assert done(), f"等不到，只有 {seen}"


try:
    surface.start()
    surface.pair_begin()
    pairing = subprocess.Popen([str(EXE), "pair", "127.0.0.1", str(surface.port), str(tmp / "pc")], stdout=subprocess.DEVNULL)
    listen(20, lambda: "paired" in seen)
    pairing.wait(10)
    app = subprocess.Popen([sys.argv[1], "--quiet", "--data", str(tmp / "pc")])
    listen(20, lambda: mate.online and {"apps", "game", "audio", "media"} <= seen)
    print("連上：", mate.name == "測試主電腦", "，啟動台", [a["name"] for a in mate.apps], "，音量", mate.audio.get("volume"), "，媒體", bool(mate.media), "，遊戲", bool(mate.run))
    surface.send("watch", to=1)
    listen(10, lambda: mate.stats)
    print("用量：", {k: v for k, v in mate.stats.items() if k != "t"})
    before = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {app.pid}).CPU; (Get-Process -Id {app.pid}).PrivateMemorySize64/1MB"], capture_output=True, text=True).stdout.split()
    time.sleep(8)
    after = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {app.pid}).CPU"], capture_output=True, text=True).stdout.split()
    print(f"助手：處理器時間每秒 {(float(after[0]) - float(before[0])) / 8 * 1000:.0f} 毫秒，記憶體 {float(before[1]):.0f} MB")
    print("通過")
finally:
    if app:
        app.kill()
        app.wait()
    surface.stop()
    shutil.rmtree(tmp, ignore_errors=True)
