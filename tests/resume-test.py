#!/usr/bin/env python3
"""寫檔到一半切斷 SMB 連線，過幾秒恢復後接著寫完。由 install-test.sh 在虛擬機外面以 root 執行。
用法：resume-test.py 密碼 掛載點 來源檔"""
import os
import socket
import subprocess
import sys
import threading
import time

password, mount, source = sys.argv[1:]
REAL, PROXY = 1445, 1446
pairs, down = [], threading.Event()


def pump(a, b):
    try:
        while data := a.recv(1 << 16):
            b.sendall(data)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def proxy(server):
    while True:
        client = server.accept()[0]
        if down.is_set():
            client.close()
            continue
        try:
            guest = socket.create_connection(("127.0.0.1", REAL))
        except OSError:
            client.close()
            continue
        pairs.append((client, guest))
        for ends in ((client, guest), (guest, client)):
            threading.Thread(target=pump, args=ends, daemon=True).start()


def cut():
    down.set()
    for pair in pairs:
        for s in pair:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    pairs.clear()
    print("已切斷連線", flush=True)
    threading.Timer(6, down.clear).start()


threading.Thread(target=proxy, args=(socket.create_server(("127.0.0.1", PROXY)),), daemon=True).start()
os.makedirs(mount, exist_ok=True)
subprocess.run(["mount", "-t", "cifs", "//127.0.0.1/Surface", mount, "-o",
                f"port={PROXY},username=display,password={password},vers=3.1.1,sec=ntlmsspi,hard,echo_interval=2"], check=True)
try:
    with open(source, "rb") as f:
        data = f.read()
    half = len(data) // 2
    with open(mount + "/resume.bin", "wb", buffering=0) as f:
        f.write(data[:half])
        os.fsync(f.fileno())
        time.sleep(5)   # 讓虛擬機裡看得到檔案正在使用
        cut()
        began = time.monotonic()
        rest = memoryview(data)[half:]
        while rest:
            rest = rest[f.write(rest):]
        os.fsync(f.fileno())
        print(f"恢復後寫完，花了 {time.monotonic() - began:.1f} 秒", flush=True)
finally:
    subprocess.run(["umount", mount])
