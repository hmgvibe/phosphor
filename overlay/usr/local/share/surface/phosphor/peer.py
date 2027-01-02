"""和主電腦的連接助手溝通：加密連線、配對、收送資料。不碰畫面，所以能單獨測試。

主電腦連過來，只有陪伴模式或配對畫面開著時才聽。一行是一則 JSON，格式見 helper/src/Hub.cs。
"""
import hashlib
import hmac
import importlib.machinery
import importlib.util
import ipaddress
import json
import os
import secrets
import select
import socket
import ssl
import subprocess
import threading
import time

from . import core

PORT = 8560
PAIR_SECONDS = 180
LONGEST = 2 << 20          # 一行最長多少，封面大約 200 KB
SILENCE = 15               # 幾秒沒有消息就當作斷線；助手最久每 5 秒會送一次


class Ended(Exception):
    """這條連線結束了。"""


def pair_code(fingerprint, theirs, ours, name):
    """兩邊比對的六位數。theirs 是主電腦的亂數，ours 是這台的。算法和 helper/src/Link.cs 的 Pairing.Code 一致。"""
    digest = hashlib.sha256(b"phosphor-link-1|" + bytes.fromhex(fingerprint) + theirs + ours + name.encode()).digest()
    return f"{int.from_bytes(digest[:6], 'big') % 1_000_000:06}"


class Lines:
    """在一條 TLS 連線上收送 JSON。同一條連線只由一個執行緒讀寫；別的執行緒要送東西，先放進 queue 再叫醒它。"""

    def __init__(self, sock):
        self.sock, self.data, self.queue = sock, b"", []
        self.lock = threading.Lock()
        self.bell, self.wake = socket.socketpair()
        self.open, self.heard = True, time.monotonic()

    def post(self, message):
        with self.lock:
            if not self.open or len(self.queue) > 50:
                return False
            self.queue.append(message)
        try:
            self.wake.send(b"!")
        except OSError:
            return False
        return True

    def send(self, message):
        self.sock.sendall(json.dumps(message, ensure_ascii=False).encode() + b"\n")

    def read(self, seconds):
        """等下一則訊息，最多 seconds 秒；時間到是 None。期間順便送出 queue 裡的東西。"""
        until = time.monotonic() + seconds
        while True:
            line, found, rest = self.data.partition(b"\n")
            if found:
                self.data, self.heard = rest, time.monotonic()
                try:
                    message = json.loads(line)
                except ValueError:
                    raise Ended("看不懂的訊息") from None
                if not isinstance(message, dict):
                    raise Ended("看不懂的訊息")
                return message
            if len(self.data) > LONGEST:
                raise Ended("訊息太長")
            left = until - time.monotonic()
            if left <= 0:
                return None
            if not self.sock.pending():
                ready, _, _ = select.select([self.sock, self.bell], [], [], left)
                if self.bell in ready:
                    self.bell.recv(4096)
                    with self.lock:
                        todo, self.queue = self.queue, []
                    for message in todo:
                        self.send(message)
                if self.sock not in ready:
                    continue
            more = self.sock.recv(65536)
            if not more:
                raise Ended("對方關閉")
            self.data += more

    def close(self):
        with self.lock:
            self.open = False
        for s in (self.sock, self.bell, self.wake):
            try:
                s.close()
            except OSError:
                pass


class Peer:
    """notify(種類, 內容) 會在別的執行緒呼叫。種類是助手送來的 t，加上：
    up、down 連上和中斷；code 要比對的數字；paired、pair-failed 配對結果。"""

    def __init__(self, folder, notify, port=PORT):
        self.folder, self.notify, self.port = folder, notify, port
        self.cert, self.key = (os.path.join(folder, n) for n in ("link-cert.pem", "link-key.pem"))
        self.saved = os.path.join(folder, "link.json")
        self.lock = threading.Lock()
        self.server = self.current = self.pairing = self.names = None
        self.strangers = []      # 還沒證明身分的連線，各自的位址

    # 開和關
    def start(self):
        """開始聽，已經在聽就不做事。失敗時丟出 OSError。"""
        if self.server:
            return
        self.make_cert()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(self.cert, self.key)
        with open(self.cert, encoding="ascii") as f:
            self.fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest()
        server = socket.create_server(("", self.port), backlog=4)
        self.port = server.getsockname()[1]
        self.server = server
        threading.Thread(target=self.accept, args=(server, context), daemon=True).start()
        if not self.names and os.name == "posix":
            self.names = threading.Thread(target=self.answer_names, daemon=True)
            self.names.start()

    def stop(self):
        server, self.server = self.server, None
        if server:
            try:
                server.shutdown(socket.SHUT_RDWR)     # 只關閉的話，正在等的 accept 不會醒
            except OSError:
                pass
            server.close()
        self.pair_cancel()
        with self.lock:
            current, self.current = self.current, None
        if current:
            current.close()

    def make_cert(self):
        if os.path.exists(self.cert) and os.path.exists(self.key):
            return
        os.makedirs(self.folder, exist_ok=True)
        old = os.umask(0o077)
        try:
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "36500",
                            "-subj", "/CN=phosphor", "-keyout", self.key, "-out", self.cert], check=True, capture_output=True, timeout=30)
        except (subprocess.SubprocessError, OSError) as e:
            raise OSError("無法建立連線用的憑證") from e
        finally:
            os.umask(old)

    def answer_names(self):
        """讓主電腦用 surface-display.local 找到這台。沒有在聽的時候不回答。"""
        loader = importlib.machinery.SourceFileLoader("surface_share", "/usr/local/bin/surface-camera-share")
        share = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(share)
        share.multicast(core.MDNS, lambda data, peer: share.mdns_reply(data, share.NAME, share.my_address(peer[0])) if self.server else None)

    # 已配對的主電腦
    def known(self):
        try:
            with open(self.saved, encoding="utf-8") as f:
                got = json.load(f)
            return got if isinstance(got, dict) and got.get("token") else {}
        except (OSError, ValueError):
            return {}

    def forget(self):
        try:
            os.remove(self.saved)
        except OSError:
            pass
        with self.lock:
            current = self.current
        if current:
            current.close()

    def send(self, do, **more):
        current = self.current
        return bool(current) and current.post({"do": do, **more})

    # 配對：使用者按下「配對連接助手」後才接受，而且只有一次機會
    def pair_begin(self):
        with self.lock:
            self.pairing = {"until": time.monotonic() + PAIR_SECONDS, "busy": False, "answer": None}

    def pair_answer(self, same):
        with self.lock:
            if self.pairing:
                self.pairing["answer"] = same

    def pair_cancel(self):
        with self.lock:
            self.pairing = None

    # 連線
    def accept(self, server, context):
        while self.server is server:
            try:
                raw, peer = server.accept()
            except OSError:
                return
            if not ipaddress.ip_address(peer[0]).is_private or len(self.strangers) >= 4 or self.strangers.count(peer[0]) >= 2:      # 同一台不能把名額占滿
                raw.close()
                continue
            self.strangers.append(peer[0])
            threading.Thread(target=self.serve, args=(raw, context, peer[0]), daemon=True).start()

    def serve(self, raw, context, address):
        lines, stranger = None, True
        try:
            raw.settimeout(8)       # 還沒證明身分以前不等太久
            lines = Lines(context.wrap_socket(raw, server_side=True))
            first = lines.read(8) or {}
            if "pair" in first:
                self.pair(lines, str(first.get("name", ""))[:60])
            elif "hello" in first:
                token, known = str(first.get("token") or ""), self.known()
                if not known or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), known["token"]):
                    lines.send({"error": "unpaired"})
                    return
                lines.send({"ok": True})
                stranger = False
                self.strangers.remove(address)
                self.talk(lines, known["name"])
        except (OSError, Ended, ValueError):
            pass
        finally:
            if stranger:
                self.strangers.remove(address)
            lines.close() if lines else raw.close()

    def talk(self, lines, name):
        with self.lock:
            old, self.current = self.current, lines
        if old:
            old.close()
        self.notify("up", {"name": name})
        said = time.monotonic()
        try:
            while True:
                message = lines.read(SILENCE)
                if message is None:
                    raise Ended("太久沒有消息")
                # 資料一直來的時候主電腦不會送 beat，所以也要主動回，否則它 20 秒沒有消息就當作斷線
                if message.get("t") == "beat" or time.monotonic() - said >= 5:
                    said = time.monotonic()
                    lines.send({"do": "beat"})
                if message.get("t") == "beat":
                    continue
                if isinstance(message.get("t"), str):
                    self.notify(message["t"], message)
        finally:
            with self.lock:
                mine = self.current is lines
                if mine:
                    self.current = None
            if mine or not self.current:
                self.notify("down", {})

    def pair(self, lines, name):
        with self.lock:
            state = self.pairing
            if not state or state["busy"] or time.monotonic() > state["until"]:
                state = None
            else:
                state["busy"] = True
        if not state:
            lines.send({"error": "closed"})
            return
        done = False
        try:
            ours = secrets.token_bytes(32)
            lines.send({"commit": hashlib.sha256(ours).hexdigest()})      # 先交出雜湊，對方送來亂數之後才公開
            theirs = bytes.fromhex(str((lines.read(8) or {}).get("nonce", "")))
            if len(theirs) != 32:
                return
            lines.send({"nonce": ours.hex()})
            self.notify("code", {"code": pair_code(self.fingerprint, theirs, ours, name), "name": name})
            agreed = False
            while True:
                if self.pairing is not state or state["answer"] is False:
                    lines.send({"error": "refused"})
                    return
                if time.monotonic() > state["until"]:
                    lines.send({"error": "late"})
                    return
                if agreed and state["answer"]:
                    break
                message = lines.read(.3)
                if message:
                    if message.get("agree") is not True:
                        return
                    agreed = True
            token = secrets.token_bytes(32).hex()
            core.write_line(self.saved, json.dumps({"name": name, "token": hashlib.sha256(token.encode()).hexdigest()}, ensure_ascii=False))
            lines.send({"token": token})
            done = True
        finally:
            with self.lock:
                if self.pairing is state:
                    self.pairing = None
            self.notify("paired" if done else "pair-failed", {"name": name})
