#!/usr/bin/env python3
"""上傳到一半切斷 SMB 連線，再確認可以馬上重新連線並重新上傳。由 install-test.sh 在虛擬機外面執行。
用法：drop-test.py 密碼 來源檔    每一步都有時間上限，全部最多約 90 秒"""
import os
import socket
import subprocess
import sys
import threading
import time

password, source = sys.argv[1:]
REAL, PROXY = 1445, 1446
RATE = 4_000_000        # 每秒位元組，放慢才來得及在中途切斷，虛擬機裡也看得到檔案正在使用
pairs = []


def close(*ends):
    for s in ends:
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def pump(a, b, slow):
    try:
        while data := a.recv(1 << 16):
            b.sendall(data)
            if slow:
                time.sleep(len(data) / RATE)
    except OSError:
        pass
    close(a, b)


def proxy(server):
    client = server.accept()[0]      # 只接一次，切斷後就不能再用這條路
    guest = socket.create_connection(("127.0.0.1", REAL), timeout=10)
    guest.settimeout(None)
    pairs.append((client, guest))
    for ends in ((client, guest, True), (guest, client, False)):
        threading.Thread(target=pump, args=ends, daemon=True).start()


def put(port, limit):
    folder, name = os.path.split(source)
    command = ["smbclient", "//127.0.0.1/Surface", "-p", str(port), "-U", f"display%{password}", "-m", "SMB3",
               "--option=client signing=required", "-c", f"lcd {folder}; put {name} drop.bin"]
    try:
        p = subprocess.run(command, capture_output=True, text=True, timeout=limit)
        return p.returncode == 0, (p.stdout + p.stderr).strip()[-200:]
    except subprocess.TimeoutExpired:
        return False, "逾時"


threading.Thread(target=proxy, args=(socket.create_server(("127.0.0.1", PROXY)),), daemon=True).start()
threading.Timer(9, lambda: close(*pairs[0])).start()
ok, text = put(PROXY, 30)
print("中途切斷：", ok, text, flush=True)
if ok:
    sys.exit("沒有在中途切斷，測試無效")
began = time.monotonic()
while time.monotonic() - began < 30:
    ok, text = put(REAL, 20)
    print(f"切斷後 {time.monotonic() - began:.1f} 秒重新上傳：", ok, text, flush=True)
    if ok:
        sys.exit(0)
    time.sleep(1)
sys.exit(1)
