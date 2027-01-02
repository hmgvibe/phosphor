#!/usr/bin/env python3
"""讓 Surface 端的 peer.py 和真正的連接助手在同一台電腦上連線。只在 Windows 上跑，先建置 Tests.csproj。

配對（相同、不同、沒開放）、拒絕陌生人、資料、指令、斷線重連，都用真的加密連線走一遍。"""
import hashlib
import importlib.util
import json
import os
import pathlib
import queue
import shutil
import socket
import ssl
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


def load():
    sys.modules["phosphor"] = package = types.ModuleType("phosphor")
    package.__path__ = [str(UI)]
    for name in ("core", "peer"):
        spec = importlib.util.spec_from_file_location("phosphor." + name, UI / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules["phosphor." + name] = module
        if name == "peer":
            package.core = sys.modules["phosphor.core"]
        spec.loader.exec_module(module)
    return sys.modules["phosphor.peer"]


peer = load()
events = queue.Queue()
tmp = pathlib.Path(tempfile.mkdtemp(prefix="phosphor-link-"))
surface = peer.Peer(str(tmp / "surface"), lambda kind, body: events.put((kind, body)), port=0)
surface.start()
PORT = str(surface.port)
running = []


def wait(kind, seconds=20, where=lambda body: True):
    until = time.monotonic() + seconds
    seen = []
    while time.monotonic() < until:
        try:
            got, body = events.get(timeout=max(.01, until - time.monotonic()))
        except queue.Empty:
            break
        seen.append(got)
        if got == kind and where(body):
            return body
    raise AssertionError(f"等不到 {kind}，只有 {seen}")


def helper(*args):
    p = subprocess.Popen([str(EXE), *args], stdout=subprocess.PIPE, text=True, encoding="utf-8")
    running.append(p)
    return p


def pair(agree_here, agree_there="yes", begin=True):
    if begin:
        surface.pair_begin()
    p = helper("pair", "127.0.0.1", PORT, str(tmp / "pc"), agree_there)
    if begin:
        code = wait("code")
        assert code["name"] == "測試主電腦", code
        assert p.stdout.readline().strip() == "code " + code["code"], "兩邊數字不同"
        if agree_here is not None:
            surface.pair_answer(agree_here)
    out = p.communicate(timeout=30)[0]
    return p.returncode, out.strip()


def step(text):
    print("✓", text, flush=True)


try:
    code, out = pair(None, begin=False)
    assert code == 1 and "沒有在等待配對" in out, out
    step("沒有按「配對」時，主電腦不能配對")

    code, out = pair(False)
    assert code == 1 and "不同" in out, out
    wait("pair-failed")
    code, out = pair(None, "no")
    assert code == 1, out
    wait("pair-failed")
    assert not surface.known()
    step("任何一邊按「不同」，都不會配對")

    code, out = pair(True)
    assert (code, out) == (0, "paired"), out
    assert wait("paired")["name"] == "測試主電腦"
    saved = (tmp / "surface/link.json").read_text(encoding="utf-8")
    assert surface.known()["name"] == "測試主電腦"
    code, out = pair(None, begin=False)
    assert code == 1 and "沒有在等待配對" in out, out
    step("兩邊數字一樣，配對一次後就不再接受")

    # 陌生人：沒有密鑰、密鑰錯誤、不是 TLS、舊版 TLS
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    for hello in ({"hello": 1}, {"hello": 1, "token": "0" * 64}, {"hello": 1, "token": json.loads(saved)["token"]}):
        with context.wrap_socket(socket.create_connection(("127.0.0.1", surface.port), 5)) as s:
            s.sendall(json.dumps(hello).encode() + b"\n")
            assert json.loads(s.recv(1000)) == {"error": "unpaired"}
    old = ssl.create_default_context()
    old.check_hostname, old.verify_mode, old.maximum_version = False, ssl.CERT_NONE, ssl.TLSVersion.TLSv1_2
    try:
        old.wrap_socket(socket.create_connection(("127.0.0.1", surface.port), 5))
        raise AssertionError("接受了舊版 TLS")
    except ssl.SSLError:
        pass
    with socket.create_connection(("127.0.0.1", surface.port), 5) as s:
        s.sendall(b"GET / HTTP/1.1\r\n\r\n" * 20)
        s.settimeout(10)
        try:
            while s.recv(1000):
                pass
        except OSError:
            pass
    time.sleep(.3)
    assert not surface.strangers, surface.strangers
    step("沒有配對的連線全部拒絕")

    run = helper("run", PORT, str(tmp / "pc"), "40")
    assert wait("up")["name"] == "測試主電腦"
    apps = wait("apps")["list"]
    assert apps and apps[0]["name"] == "下載" and apps[0]["icon"], apps
    step("連上後收到啟動台，含圖示")
    surface.send("watch", to=1)
    stats = wait("stats", where=lambda b: "clock" in b)
    assert 0 <= stats["cpu"] <= 100 and stats["ram"][1] > 1, stats
    step("每秒的用量：" + json.dumps({k: v for k, v in stats.items() if k != "t"}))
    surface.send("run", id="不存在")
    assert wait("done")["ok"] is False
    step("只能打開清單裡的程式")
    began = time.monotonic()
    line = surface.current
    while time.monotonic() - began < 24:        # 要比助手的 20 秒時限長：資料一直來的時候也不能斷線
        time.sleep(.5)
        assert surface.current is line, f"{time.monotonic() - began:.0f} 秒後斷線了"
    step("持續傳用量時連線也保持著")
    surface.send("watch", to=0)
    time.sleep(7)
    assert surface.current, "沒有資料時斷線了"
    step("沒有資料要送時，連線也保持著")

    surface.stop()
    wait("down")
    surface.start()
    assert surface.port == int(PORT)
    wait("up", 15)
    step("中斷後自動接回")
    surface.forget()
    wait("down")
    time.sleep(7)
    assert not surface.current
    step("解除配對後不能再連")

    # 換了一張憑證（有人假冒這台 Surface）：主電腦不能把密鑰送出去
    (tmp / "surface/link.json").write_text(saved, encoding="utf-8")
    surface.stop()
    for name in ("link-cert.pem", "link-key.pem"):
        (tmp / "surface" / name).unlink()
    while not events.empty():
        events.get()
    surface.start()
    time.sleep(8)
    assert not surface.current and events.empty(), "憑證不同還是連上了"
    step("憑證不同就不送出密鑰")
    print("通過")
finally:
    for p in running:
        if p.poll() is None:
            p.kill()
        p.wait()
    surface.stop()
    shutil.rmtree(tmp, ignore_errors=True)
