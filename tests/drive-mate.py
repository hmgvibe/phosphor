#!/usr/bin/env python3
"""mate-test.sh 用：看虛擬機的進度截圖，並扮演主電腦的連接助手，從虛擬機外面配對、連線和送資料。
用法：drive-mate.py monitor 紀錄檔 截圖資料夾 連接埠"""
import hashlib
import importlib.util
import json
import pathlib
import secrets
import socket
import ssl
import sys
import threading
import time
import types

MON, LOG, OUT, PORT = sys.argv[1:5]
UI = pathlib.Path(__file__).resolve().parent.parent / "overlay/usr/local/share/surface/phosphor"


def load():
    sys.dont_write_bytecode = True
    sys.modules["phosphor"] = package = types.ModuleType("phosphor")
    package.__path__ = [str(UI)]
    for name in ("core", "peer"):
        spec = importlib.util.spec_from_file_location("phosphor." + name, UI / (name + ".py"))
        module = sys.modules["phosphor." + name] = importlib.util.module_from_spec(spec)
        setattr(package, name, module)
        spec.loader.exec_module(module)
    return sys.modules["phosphor.peer"]


pair_code = load().pair_code
say = lambda *a: print("PC:", *a, flush=True)


class Link:
    def __init__(self):
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode, context.minimum_version = False, ssl.CERT_NONE, ssl.TLSVersion.TLSv1_3
        self.sock = context.wrap_socket(socket.create_connection(("127.0.0.1", int(PORT)), 5))
        self.sock.settimeout(30)
        self.file = self.sock.makefile("rb")
        self.seal = hashlib.sha256(self.sock.getpeercert(True)).hexdigest()

    def send(self, **m):
        self.sock.sendall(json.dumps(m).encode() + b"\n")

    def read(self):
        return json.loads(self.file.readline() or b"{}")


def until(f, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            got = f()
            if got:
                return got
        except (OSError, ValueError):
            pass
        time.sleep(.5)
    raise SystemExit("主電腦等不到虛擬機")


def computer():
    def pair():
        link = Link()
        link.send(pair=1, name="測試主電腦")
        commit = link.read().get("commit")
        if not commit:
            return None
        ours = secrets.token_bytes(32)
        link.send(nonce=ours.hex())
        theirs = bytes.fromhex(link.read()["nonce"])
        assert hashlib.sha256(theirs).hexdigest() == commit
        code = pair_code(link.seal, ours, theirs, "測試主電腦")
        say(f"code {code[:3]} {code[3:]}")
        link.send(agree=True)
        return link.read().get("token"), link.seal

    token, seal = until(pair, 30)
    say("token", bool(token))

    def hello():
        link = Link()
        assert link.seal == seal
        link.send(hello=1, name="測試主電腦", token=token)
        return link if link.read().get("ok") else None
    link = until(hello, 40)
    say("connected")
    link.send(t="apps", list=[{"id": "1", "name": "音樂", "icon": None}])
    link.send(t="audio", volume=50, muted=False)
    link.send(t="game", name=None)
    media = dict(t="media", title="歌曲名稱", artist="演出者", album="", kind="music", length=242, seek=True, previous=True, next=True, cover=None, tone="#5b8f7b")
    link.send(**media, playing=True, at=60)

    def beat():
        while True:
            time.sleep(5)
            try:
                link.send(t="beat")
            except OSError:
                return
    threading.Thread(target=beat, daemon=True).start()
    while True:
        got = link.read()
        if not got:
            say("closed")
            return
        if got.get("do") != "beat":
            say("got", json.dumps(got))
        if got.get("do") == "seek":
            link.send(**media, playing=True, at=got["to"])
        elif got.get("do") == "play":
            link.send(**media, playing=False, at=70)


mon = until(lambda: (lambda s: (s.connect(MON), s)[1])(socket.socket(socket.AF_UNIX)), 20)
seen, began, paired = 0, time.monotonic(), False
while time.monotonic() - began < 420:
    time.sleep(.15)
    try:
        lines = pathlib.Path(LOG).read_text(encoding="utf-8", errors="replace").replace("\r", "").split("\n")
    except OSError:
        continue
    for line in lines[seen:-1]:
        seen += 1
        if line.startswith("SHOT "):
            mon.sendall(f"screendump {OUT}/{line[5:].strip()}.ppm\n".encode())
        elif line == "PAIR" and not paired:
            paired = True
            threading.Thread(target=computer, daemon=True).start()
        elif line == "MATE-END":
            time.sleep(3)
            sys.exit(0)
sys.exit("陪伴模式的測試沒有走完")
