"""不需要 Linux 映像就能跑的檢查。執行：python tests/test_static.py"""
import http.server
import types
import json
import io
import hashlib
import importlib.machinery
import importlib.util
import os
import pathlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import unittest.mock
import xml.etree.ElementTree as ET
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "overlay"
BASH = os.environ.get("BASH_EXE") or shutil.which("bash")


def scripts():
    for p in ROOT.rglob("*"):
        if p.is_file() and ".git" not in p.parts and "out" not in p.parts:
            head = p.read_bytes()[:40]
            if head.startswith(b"#!") and b"python" not in head and b"nft" not in head:
                yield p


UI = OVERLAY / "usr/local/share/surface/phosphor"


def load_ui(name="core"):
    """預設載入主畫面的判斷部分；也可以指定 bin 裡的程式。"""
    path = str(UI / "core.py" if name == "core" else OVERLAY / "usr/local/bin" / name)
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.dont_write_bytecode = True
    loader.exec_module(mod)
    return mod


class Splash(unittest.TestCase):
    THEME = OVERLAY / "usr/share/plymouth/themes/phosphor"

    def test_images(self):
        import re
        script = (self.THEME / "phosphor.script").read_text(encoding="utf-8")
        n = {k: int(re.search(rf"^{k} = (\d+);", script, re.M)[1]) for k in ("DRAW", "RISE", "COUNT")}
        want = {f"p{i}.png" for i in range(n["DRAW"])} | {f"s{i}.png" for i in range(n["RISE"])} | {"final.png"}
        want |= set(re.findall(r'Image\("(\w+\.png)"\)', script))
        self.assertEqual({p.name for p in self.THEME.glob("*.png")}, want)
        self.assertEqual(len(re.findall(r"^L\[\d+\]\.x", script, re.M)), n["COUNT"])
        self.assertLess(sum(p.stat().st_size for p in self.THEME.iterdir()), 500_000)
        for a, b in ("()", "{}"):
            self.assertEqual(script.count(a), script.count(b))

    def handover(self, played):
        # 假的 /proc 時鐘：每等一次就前進 0.1 秒
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "bin").mkdir()
            (d / "7").mkdir()
            put = lambda name, text: (d / name).write_text(text, encoding="utf-8", newline="\n")
            put("ticks", str(played))
            put("7/stat", "7 (plymouthd) S " + " ".join(["0"] * 18) + " 100 0 0\n")
            tick = 'n=$(cat "$D/ticks"); echo "$(((n + 100) / 100)).$(printf %02d $(((n + 100) % 100))) 0" > "$D/uptime"'
            put("bin/pgrep", "#!/bin/sh\n" + (tick + "; echo 7\n" if played is not None else "exit 1\n"))
            put("bin/sleep", '#!/bin/sh\necho $(($(cat "$D/ticks") + 10)) > "$D/ticks"\n' + tick + "\n")
            put("bin/plymouth", '#!/bin/sh\necho "$1 $(cat "$D/ticks")" >> "$D/log"\n')
            for p in (d / "bin").iterdir():
                p.chmod(0o755)
            root = d.as_posix()
            run = subprocess.run(["bash", "-c", 'D=$(cd "$1" && pwd); export D PROC=$D OUT=$D/out PATH="$D/bin:$PATH"; sh "$2"', "x", root,
                                  (OVERLAY / "usr/local/sbin/phosphor-handover").as_posix()], capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            return (d / "log").read_text().split() if (d / "log").exists() else None

    def test_handover(self):
        import re
        need = int(re.search(r"^NEED=(\d+)", (OVERLAY / "usr/local/sbin/phosphor-handover").read_text(encoding="utf-8"), re.M)[1])
        script = (self.THEME / "phosphor.script").read_text(encoding="utf-8")
        count = int(re.search(r"^COUNT = (\d+);", script, re.M)[1])
        start = int(re.search(r"letters\((\d+)\);", script)[1])
        step, fade = map(int, re.search(r"t - from - i \* (\d+)\) / (\d+)", script).groups())
        end = start + (count - 1) * step + fade          # 最後一個字母完全出現是第幾張
        self.assertGreaterEqual(need, end * 2 + 50)      # 每張 0.02 秒，再留半秒
        self.assertEqual(self.handover(170), ["deactivate", str(170 + -(-(need - 170) // 10) * 10)])   # 硬碟開機：等動畫播完
        self.assertEqual(self.handover(1300), ["deactivate", "1300"])                                  # 隨身碟開機：早就播完，不多等
        self.assertIsNone(self.handover(None))                                                         # 沒有動畫：直接繼續

    def test_watch(self):
        spec = importlib.util.spec_from_file_location("watch", ROOT / "tests/watch-splash.py")
        watch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(watch)
        final = bytearray(bytes(watch.BG) * (40 * 20))
        for x in range(10, 30):
            final[3 * (10 * 40 + x):3 * (10 * 40 + x) + 3] = bytes(watch.INK)
        final = (40, 20, bytes(final))
        points = watch.ink_points(final)
        def screen(name, text):
            d = bytearray(bytes(watch.BG) * (100 * 60))
            for y in range(20 if name else 0):
                d[3 * ((20 + y) * 100 + 30):3 * ((20 + y) * 100 + 70)] = final[2][3 * 40 * y:3 * 40 * (y + 1)]
            if text:
                d[0:3 * 60] = b"\xaa" * 180
            return 100, 60, bytes(d)
        self.assertEqual(watch.judge(screen(True, False), points, final), (1, False))
        self.assertEqual(watch.judge(screen(True, True), points, final), (1, True))
        self.assertEqual(watch.judge(screen(False, False), points, final), (0, False))


class Install(unittest.TestCase):
    """用假的系統工具執行安裝程式，確認該拒絕時完全沒有碰硬碟。真正的安裝由 install-test.sh 在虛擬機測。"""
    DANGER = ("blockdev", "wipefs", "blkdiscard", "sfdisk", "mkfs.vfat", "mkfs.ext4", "mount", "umount", "efibootmgr", "tar")

    def go(self, mode, request=None, tran="usb", disks="nvme0n1 disk nvme", ac="1", mounted="", installed=False):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            for sub in ("bin", "run/user/1000", "etc", "sys/block/nvme0n1/device", "sys/class/power_supply/AC"):
                (d / sub).mkdir(parents=True)
            put = lambda name, text: (d / name).write_text(text, encoding="utf-8", newline="\n")
            fakes = {n: f'echo "{n} $*" >> "$LOG"; exit 1' for n in self.DANGER}
            fakes |= {"findmnt": "echo /dev/sda2", "id": "echo 1000", "mountpoint": "exit 0", "df": "echo Used; echo 1842M", "lsblk": f"""case "$*" in
                *PKNAME*) echo sda ;; *"TRAN /dev"*) echo {tran} ;; *NAME,TYPE,TRAN*) echo "sda disk usb"; printf '%b\\n' "{disks}" ;;
                *SIZE*) echo 128035676160 ;; *MOUNTPOINTS*) echo "{mounted}" ;; *FSTYPE*) echo "BitLocker  ebd0a0a2" ;; esac"""}
            for n, body in fakes.items():
                put("bin/" + n, "#!/bin/bash\n" + body + "\n")
                os.chmod(d / "bin" / n, 0o755)
            put("sys/block/nvme0n1/device/model", "Test SSD  \n")
            put("sys/block/nvme0n1/device/serial", "S123 \n")
            put("sys/class/power_supply/AC/type", "Mains\n")
            put("sys/class/power_supply/AC/online", ac + "\n")
            if request:
                put("run/user/1000/surface-install", request + "\n")
            if installed:
                put("etc/phosphor-installed", "")
            script = 'export PATH="$PWD/bin:$PATH" LOG="$PWD/log" SYS="$PWD/sys" RUN="$PWD/run" ETC="$PWD/etc"; bash "$0" "$1"'
            r = subprocess.run([BASH, "-c", script, (OVERLAY / "usr/local/sbin/surface-install").as_posix(), mode],
                               cwd=d, capture_output=True, text=True, encoding="utf-8")
            touched = (d / "log").read_text() if (d / "log").exists() else ""
            state = d / "run/surface-install/status"
            return r, touched, state.read_text(encoding="utf-8") if state.exists() else ""

    def test_refuse(self):
        good = "S123-128035676160"
        for case in ({}, {"request": "S999-1"}, {"request": good, "tran": "nvme"}, {"request": good, "ac": "0"},
                     {"request": good, "disks": "nvme0n1 disk nvme\\nnvme1n1 disk nvme"}, {"request": good, "disks": ""},
                     {"request": good, "mounted": "/mnt"}, {"request": good, "installed": True}):
            with self.subTest(case):
                r, touched, state = self.go("run", **case)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(touched, "")
                self.assertTrue(state.startswith("error|"), state + r.stderr)
        r, touched, state = self.go("run", request=good)   # 條件都符合才會開始；假工具讓第一步就失敗
        self.assertIn(touched.split()[0], ("blockdev", "wipefs"))
        self.assertNotIn("mkfs", touched)
        self.assertIn("清空內建硬碟時發生錯誤", state)

    def test_info(self):
        r, touched, state = self.go("info")
        self.assertEqual((r.returncode, touched, state), (0, "", ""), r.stderr)
        got = load_ui().install_target(r.stdout)
        self.assertEqual(got, {"model": "Test SSD", "gb": "128", "content": "Windows（BitLocker 加密）", "id": "S123-128035676160"})
        self.assertIsNone(load_ui().install_target("error"))
        self.assertEqual(load_ui().install_progress("42|複製"), (.42, "複製"))
        self.assertEqual(load_ui().install_progress("error|壞了"), (None, "壞了"))


class Disk(unittest.TestCase):
    """用假的分割區資料測試資料碟；真正的建立和連線由 install-test.sh 在虛擬機測。"""
    def load(self):
        loader = importlib.machinery.SourceFileLoader("surface_disk", str(OVERLAY / "usr/local/sbin/surface-disk"))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("surface_disk", loader))
        loader.exec_module(mod)
        return mod

    def setup(self, d, labels=("phosphor-esp", "phosphor-a", "phosphor-b"), gb=256, root="nvme0n1p2"):
        """假的硬碟：512 MB 的開機分割區，後面是兩個 16 GB 的系統區，和你現在的 Surface 一樣。"""
        m, d = self.load(), pathlib.Path(d)
        sizes, at = [512] + [16384] * (len(labels) - 1), 2048
        (d / "nvme0n1/queue").mkdir(parents=True)
        (d / "nvme0n1/size").write_text(str(gb * 1000 ** 3 // 512))
        (d / "nvme0n1/queue/logical_block_size").write_text("512")
        for i, size in enumerate(sizes, 1):
            (d / f"nvme0n1p{i}").mkdir()
            (d / f"nvme0n1p{i}/start").write_text(str(at))
            (d / f"nvme0n1p{i}/size").write_text(str(size * 2048))
            at += size * 2048
        m.BLOCK, m.INSTALLED, m.BEFORE = str(d), str(d), str(d / "state/before")
        self.calls, self.fail = [], ""
        # 加密區打開後，lsblk 會多列一層 crypt，不能當成分割區
        rows = "nvme0n1 disk \n" + "".join(f"nvme0n1p{i} part {n}\n" for i, n in enumerate(labels, 1)) + "surface-vault crypt \n"

        def sh(*a, stdin=None, check=True):
            self.calls.append((a, stdin))
            if a[0] == self.fail and check:
                raise m.Problem("壞了")
            if a[0] == "findmnt":
                return f"/dev/{root}\n"
            if a[0] == "lsblk":
                return "nvme0n1\n" if "PKNAME" in a else rows
            return '/dev/nvme0n1p4 : start= 1, size= 2, name="phosphor-data"\n' if a[:2] == ("sfdisk", "-d") else ""
        m.sh = sh
        return m, at

    def test_create(self):
        with tempfile.TemporaryDirectory() as d:
            m, end = self.setup(d)
            m.create()
            text = next(s for a, s in self.calls if "--append" in a)
            self.assertEqual(text, f'start={end}, type={m.LINUX}, name="phosphor-data"\n')
            made = [a for a, _ in self.calls if a[0] == "mkfs.ext4"]
            self.assertEqual([a[-1] for a in made], ["/dev/nvme0n1p4"])
            self.assertTrue(os.path.exists(m.BEFORE))
            self.assertAlmostEqual(m.layout()[3] / 1e9, 256 - 34.9, delta=.3)

    def test_create_refuses(self):
        three = ("phosphor-esp", "phosphor-a", "phosphor-b")
        for case in ({"labels": three + ("phosphor-data",)}, {"gb": 36}, {"labels": ("EFI", "Windows", "x")}, {"root": "sda2"}):
            with self.subTest(case), tempfile.TemporaryDirectory() as d:
                m, _ = self.setup(d, **case)
                self.assertRaises(m.Problem, m.create)
                self.assertFalse([a for a, _ in self.calls if a[0] in ("sfdisk", "partx", "wipefs", "mkfs.ext4")])
        with tempfile.TemporaryDirectory() as d:   # 格式化失敗要還原，才能再試
            m, _ = self.setup(d)
            self.fail = "mkfs.ext4"
            self.assertRaises(m.Problem, m.create)
            self.assertEqual(self.calls[-1][0][-3:], ("--delete", "/dev/nvme0n1", "4"))

    def test_password(self):
        m = self.load()
        with tempfile.TemporaryDirectory() as d:
            m.password_file = lambda: os.path.join(d, "surface-display/disk-password")
            m.new_password()
            first = m.read(m.password_file())
            self.assertRegex(first, m.PASSWORD)
            m.new_password()
            self.assertEqual(m.read(m.password_file()), first)

    def test_firewall(self):
        m, got = self.load(), []
        m.sh = lambda *a, stdin=None: got.append(stdin)
        m.firewall(set())
        m.firewall({"10.0.0.2"})
        self.assertNotIn("add", got[0])
        self.assertIn("{ 10.0.0.2 }", got[1])
        rules = (OVERLAY / "etc/nftables.conf").read_text(encoding="utf-8")
        self.assertEqual([x.strip() for x in rules.splitlines() if "445" in x], ["ip saddr @disk_clients tcp dport 445 accept"])
        self.assertIn("server signing = mandatory", m.CONFIG)
        self.assertNotIn("guest ok", m.CONFIG)

    def test_state(self):
        ui = load_ui()
        g = 1 << 30
        self.assertEqual(ui.disk_state(json.dumps({"state": "on", "free": 200 * g, "total": 205 * g})),
                         ("on", "剩 200 GB", "剩 200 GB，共 205 GB"))
        self.assertEqual(ui.disk_state('{"state": "error", "text": "壞了"}'), ("error", "有問題", "壞了"))
        self.assertEqual(ui.disk_state("")[0], "")

    def test_open_files(self):
        """格式照核心 7.3.10 的 fs/smb/server/vfs_cache.c。"""
        entry = "tree_id:\t0x1\nstate:\tinited\ncreate_options:\t0x{:08x}\ndesired_access:\t0x{:08x}\nflags:\t{}\nname:\t{}\n\n"
        m = self.load()
        read, write = entry.format(0x40, 0x120089, "none", "影片.mp4"), entry.format(0x40, 0x12019f, "durable", "報告: a.docx")
        folder, look = entry.format(0x21, 0x100081, "none", "files"), entry.format(0, 0x80, "attrib-only", "x")
        self.assertEqual(m.open_files(""), ([], False))
        self.assertEqual(m.open_files(folder + look), ([], False))
        self.assertEqual(m.open_files(read + read + folder), (["影片.mp4"], False))
        self.assertEqual(m.open_files(read + write), (["影片.mp4", "報告: a.docx"], True))
        self.assertNotIn("durable", m.CONFIG)     # 7.3.10 的斷線接續在虛擬機測試中接不回來

    def test_busy(self):
        busy = load_ui().disk_busy
        self.assertEqual(busy(""), (0, ""))
        self.assertEqual(busy('{"state": "on", "files": [], "count": 0}'), (0, ""))
        self.assertEqual(busy('{"files": ["a"], "count": 1}'), (1, "主電腦還在使用「a」"))
        self.assertEqual(busy('{"files": ["a", "b"], "count": 4}'), (4, "主電腦還在使用「a」等 4 個檔案"))

    def test_battery_empty(self):
        empty = load_ui().battery_empty
        self.assertTrue(empty((3, "Discharging")))
        for case in (None, (4, "Discharging"), (3, "Charging"), (1, "Not charging")):
            self.assertFalse(empty(case))

    def test_layout_is_8gb(self):
        """系統固定占 8 GB，其餘都給資料碟。"""
        text = (OVERLAY / "usr/local/sbin/surface-install").read_text(encoding="utf-8")
        root = int(re.search(r"^ROOT_MB=(\d+)", text, re.M)[1])
        self.assertEqual(512 + 2 * root, 8192)
        self.assertIn('name="phosphor-data"\nEOF', text)


class Update(unittest.TestCase):
    def setUp(self):
        loader = importlib.machinery.SourceFileLoader("surface_update", str(OVERLAY / "usr/local/sbin/surface-update"))
        self.m = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        sys.dont_write_bytecode = True
        loader.exec_module(self.m)
        self.m.streaming = lambda: False
        self.m.time = types.SimpleNamespace(monotonic=time.monotonic, sleep=lambda s: None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def serve(self, files, cut=0):
        """假的 GitHub：cut 大於 0 時，第一次只送這麼多就斷線。"""
        asked = []

        class Web(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                nonlocal cut
                data = files.get(self.path)
                if data is None:
                    return self.send_error(404)
                asked.append(self.headers.get("Range"))
                start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                part, cut = data[start:start + cut] if cut else data[start:], 0
                self.wfile.write(part)

            def log_message(self, *a):
                pass
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        return f"http://127.0.0.1:{web.server_port}", asked

    def test_download(self):
        data = os.urandom(3_000_000)
        good = {"version": 105, "file": "phosphor-105.tar.zst", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        base, asked = self.serve({"/update.json": json.dumps(good).encode(), "/phosphor-105.tar.zst": data}, cut=0)
        info = self.m.latest(base)
        base2, asked = self.serve({"/phosphor-105.tar.zst": data}, cut=1_000_000)
        info["url"] = base2 + "/phosphor-105.tar.zst"
        pathlib.Path(self.dir, "phosphor-104.tar.zst").write_bytes(b"old")
        path = self.m.download(info, self.dir, lambda: None, lambda p: None)
        self.assertEqual(pathlib.Path(path).read_bytes(), data)
        self.assertEqual(asked, [None, "bytes=1000000-"])          # 斷線後從斷掉的地方接著下載
        self.assertEqual(os.listdir(self.dir), ["phosphor-105.tar.zst"])
        info["sha256"] = "0" * 64
        with self.assertRaises(self.m.Problem):
            self.m.download(info, self.dir, lambda: None, lambda p: None)
        self.assertEqual(os.listdir(self.dir), [])                 # 核對不符就刪除

    def test_latest(self):
        good = {"version": 105, "file": "phosphor-105.tar.zst", "size": 9, "sha256": "a" * 64}
        for bad in ({"version": "105"}, {"file": "../x"}, {"file": "phosphor-106.tar.zst"}, {"size": 0},
                    {"size": 1 << 40}, {"sha256": "zz"}, {"sha256": None}):
            with self.subTest(bad), self.assertRaises(self.m.Problem):
                self.m.latest(self.serve({"/update.json": json.dumps(good | bad).encode()})[0])
        with self.assertRaises(self.m.Problem):
            self.m.latest(self.serve({})[0])
        self.m.fetch = lambda url: io.BytesIO(json.dumps(good).encode())
        source = (OVERLAY / "etc/phosphor-update").read_text().strip()
        self.assertEqual(self.m.latest(source)["url"],
                         "https://github.com/hmgvibe/phosphor/releases/download/build-105/phosphor-105.tar.zst")

    @unittest.skipUnless(shutil.which("openssl"), "需要 openssl")
    def test_signature(self):
        """有公鑰時：簽對了才接受；沒有簽章、別人簽的、內容改過都要拒絕。"""
        good = json.dumps({"version": 105, "file": "phosphor-105.tar.zst", "size": 9, "sha256": "a" * 64}).encode()
        pathlib.Path(self.dir, "m").write_bytes(good)
        for k in ("mine", "other"):
            for args in (["genpkey", "-algorithm", "ed25519", "-out", k], ["pkey", "-in", k, "-pubout", "-out", k + ".pub"],
                         ["pkeyutl", "-sign", "-inkey", k, "-rawin", "-in", "m", "-out", k + ".sig"]):
                subprocess.run(["openssl", *args], cwd=self.dir, check=True, capture_output=True)
        read = lambda n: pathlib.Path(self.dir, n).read_bytes()
        self.m.PUBLIC_KEY = os.path.join(self.dir, "mine.pub")
        base = lambda data, **sig: self.serve({"/update.json": data, **{"/update.json.sig": s for s in sig.values()}})[0]
        self.assertEqual(self.m.latest(base(good, sig=read("mine.sig")))["version"], 105)
        for text, url in (("沒有簽章", base(good)), ("不正確", base(good, sig=read("other.sig"))), ("不正確", base(good, sig=b"")),
                          ("不正確", base(good.replace(b"105", b"106"), sig=read("mine.sig")))):
            with self.subTest(text), self.assertRaisesRegex(self.m.Problem, text):
                self.m.latest(url)

    def test_sign_tool(self):
        """簽章工具在核對沒過時不簽。"""
        spec = importlib.util.spec_from_file_location("sign_release", ROOT / "tools/sign-release.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        info = {"version": 126, "file": "phosphor-126.tar.zst", "size": 9, "sha256": "a" * 64}
        self.assertEqual(tool.problems(info, 126, "b" * 40, True, True), [])
        for bad in ((info | {"version": 127}, True, True), (info | {"sha256": "x"}, True, True), (info, False, True), (info, True, False)):
            self.assertEqual(len(tool.problems(bad[0], 126, "b" * 40, *bad[1:])), 1)
        self.assertFalse(tool.KEY.is_relative_to(ROOT))     # 私鑰一定在倉庫外面
        flow = (ROOT / ".github/workflows/build.yml").read_text(encoding="utf-8")
        self.assertIn("--draft", flow)
        self.assertNotIn("--draft=false", flow)

    def test_apply(self):
        """沒有準備好的更新就不動；有的話才設定試用並重新開機。"""
        ran = []
        self.m.STATE = self.dir
        self.m.subprocess = types.SimpleNamespace(run=lambda a, **k: ran.append(a[-1]) or types.SimpleNamespace(returncode=0, stderr=""))
        with self.assertRaises(self.m.Problem):
            self.m.apply()
        self.assertEqual(ran, [])
        self.m.write(self.dir + "/update-ready", "105")
        self.m.apply()
        self.assertEqual(ran, ["try", "reboot"])
        self.assertEqual((self.m.read(self.dir + "/update-pending"), os.path.exists(self.dir + "/update-ready")), ("105", False))

    def test_text(self):
        ui = load_ui()
        line = json.dumps({"state": "downloading", "version": 105, "progress": .5, "text": ""})
        self.assertEqual(ui.update_text(line), ("downloading", "正在下載版本 105（50%）"))
        self.assertEqual(ui.update_text(""), ("", ""))
        self.assertIn("104", ui.update_text("", "104")[1])
        self.assertEqual(ui.update_text("", "", "105")[0], "ready")
        note = ui.update_notice
        self.assertEqual(note("", "", "", ""), ("", ""))
        self.assertEqual(note("105", "104", "", "")[0], "ready")
        self.assertEqual(note("", "105", "", "")[0], "done")
        self.assertEqual(note("", "105", "", "done 105")[0], "")
        self.assertEqual(note("", "105", "106", "done 105")[0], "failed")
        self.assertEqual(note("", "105", "106", "failed 106")[0], "")
        self.assertEqual(note("", "", "", "", "107"), ("trial", "已更新到版本 107，正在確認運作正常…"))
        for junk in ("[]", "3", "{}", '{"state": "ready"}'):
            self.assertEqual(ui.update_text(junk), ("", ""))

    def test_confirm(self):
        """試用新版時馬上留下記號給主畫面；確認正常才設為預設並清掉記號，不正常就重新開機。"""
        for good in (True, False):
            ran, seen, clock = [], [], [0]
            self.m.STATE, self.m.RUN = self.dir + f"/state{good}", self.dir + f"/run{good}"
            self.m.VERSION_FILE = self.dir + "/version"
            self.m.write(self.m.VERSION_FILE, "107")
            trial = lambda: self.m.read(self.m.RUN + "/trial")
            self.m.subprocess = types.SimpleNamespace(
                run=lambda a, **k: ran.append(a[1]) or types.SimpleNamespace(returncode=0, stdout="b a \n"))
            self.m.healthy = lambda: seen.append(trial()) or ([["1"], ["2"]] if good else None)
            self.m.time = types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda n: clock.__setitem__(0, clock[0] + n))
            self.m.confirm()
            self.assertEqual(set(seen), {"107"})
            self.assertEqual(ran, ["where", "env"] if good else ["where", "reboot"])
            self.assertEqual((trial(), self.m.read(self.m.STATE + "/update-done")), ("", "107") if good else ("107", ""))

    def test_confirm_locked(self):
        """加密後要等輸入 PIN。畫面正常時關機，下次再試同一版；畫面不正常或解不開，就回到原本的版本。"""
        m = self.m
        for case, last in (("off", "retry"), ("off early", "exit"), ("trouble", "exit"), ("broken", "reboot"), ("unlock", "done")):
            ran, clock, handler = [], [0], [None]
            m.STATE, m.RUN = self.dir + f"/s{case}", self.dir + f"/r{case}"
            m.VAULT_MARK, m.VAULT_OPEN, m.VAULT_TROUBLE = (f"{self.dir}/{case}-{n}" for n in ("mark", "open", "trouble"))
            m.VERSION_FILE = self.dir + "/version"
            m.write(m.VERSION_FILE, "129")
            m.write(m.VAULT_MARK, "")
            if case == "trouble":
                m.write(m.VAULT_TROUBLE, "")

            def run(a, **_):
                ran.append(a[-1] if a[1] == "env" else a[1])
                return types.SimpleNamespace(returncode=0, stdout="a b \n")

            def sleep(n):
                clock[0] += n
                if clock[0] >= {"off": 30, "off early": 6, "trouble": 1000}.get(case, 9e9):
                    handler[0]()
                if case == "unlock" and clock[0] >= 1000:      # 等很久才輸入 PIN 也可以
                    m.write(m.VAULT_OPEN, "")
            m.subprocess = types.SimpleNamespace(run=run)
            m.signal = types.SimpleNamespace(SIGTERM=15, SIG_DFL=None, signal=lambda _, f: handler.__setitem__(0, f))
            m.healthy = lambda: None if case == "broken" else [["1"], ["2"]]
            m.time = types.SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep)
            try:
                m.confirm()
            except SystemExit:
                ran.append("exit")
            self.assertEqual(ran[1:], {"retry": ["a", "exit"], "exit": ["exit"], "reboot": ["reboot"], "done": [""]}[last], case)
            if case == "unlock":
                self.assertGreaterEqual(clock[0], 1060)        # 解鎖後還要再觀察
                self.assertIsNone(handler[0])

    def test_slot(self):
        """開機環境檔要剛好 1024 位元組，GRUB 才認得；兩個開機設定都要能選系統區。"""
        slot = (OVERLAY / "usr/local/sbin/surface-slot").as_posix()
        for sub in ("EFI/BOOT", "EFI/debian"):
            pathlib.Path(self.dir, sub).mkdir(parents=True)
        r = subprocess.run([BASH, slot, "esp", ".", "AAA", "BBB", "12AB-34CD"], cwd=self.dir, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        env = pathlib.Path(self.dir, "EFI/phosphor/grubenv")
        self.assertEqual(env.read_bytes(), b"# GRUB Environment Block\nslot=a\ntry=\n".ljust(1024, b"#"))
        subprocess.run([BASH, slot, "env", "EFI/phosphor/grubenv", "a", "b"], cwd=self.dir, check=True)
        self.assertEqual(env.read_bytes(), b"# GRUB Environment Block\nslot=a\ntry=b\n".ljust(1024, b"#"))
        for sub in ("BOOT", "debian"):
            cfg = pathlib.Path(self.dir, "EFI", sub, "grub.cfg").read_text()
            self.assertIn("--set=esp 12AB-34CD", cfg)
            self.assertLess(cfg.index("save_env"), cfg.index("configfile"))
            self.assertNotIn("\\$", cfg)


class Carry(unittest.TestCase):
    def test_carry(self):
        """換版本時帶著設定、瀏覽器和下載的檔案；重做一次時，已經移除的東西不能留下。"""
        slot = (OVERLAY / "usr/local/sbin/surface-slot").as_posix()
        with tempfile.TemporaryDirectory() as tmp:
            old, new = pathlib.Path(tmp, "old"), pathlib.Path(tmp, "new")
            (new / "home/display").mkdir(parents=True)
            files = ["home/display/.config/surface-display/host", "home/display/.local/share/phosphor/firefox/firefox",
                     "home/display/.config/phosphor-browser/places.sqlite", "home/display/Downloads/檔案.pdf"]
            for f in files + ["home/display/.cache/big", "home/display/.local/state/sway.log"]:
                (old / f).parent.mkdir(parents=True, exist_ok=True)
                (old / f).write_text("1")

            def run():
                r = subprocess.run([BASH, slot, "carry", "new", "old"], cwd=tmp, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0, r.stderr)
                return sorted(p.relative_to(new).as_posix() for p in new.rglob("*") if p.is_file())
            self.assertEqual(run(), sorted(files))      # 暫存和紀錄不帶
            (old / files[0]).write_text("2")
            shutil.rmtree(old / "home/display/.local/share/phosphor")
            self.assertEqual(run(), sorted(f for f in files if "phosphor/firefox" not in f))
            self.assertEqual((new / files[0]).read_text(), "2")


    def test_encrypted(self):
        """加密後，個人資料絕對不能複製到沒加密的系統區；加密的標記要帶過去，新版才會要求 PIN。"""
        slot = (OVERLAY / "usr/local/sbin/surface-slot").as_posix()
        with tempfile.TemporaryDirectory() as tmp:
            old, new = pathlib.Path(tmp, "old"), pathlib.Path(tmp, "new")
            (new / "home/display").mkdir(parents=True)
            for f in ("home/display/.config/a", "home/display/.local/share/phosphor/b", "home/display/Downloads/c", "etc/phosphor-vault", "etc/machine-id",
                      "etc/NetworkManager/system-connections/home.nmconnection", "var/lib/NetworkManager/seen-bssids"):
                (old / f).parent.mkdir(parents=True, exist_ok=True)
                (old / f).write_text("1")
            r = subprocess.run([BASH, slot, "carry", "new", "old"], cwd=tmp, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(sorted(p.relative_to(new).as_posix() for p in new.rglob("*") if p.is_file()), ["etc/machine-id", "etc/phosphor-vault"])


class VaultTest(unittest.TestCase):
    def setUp(self):
        for name in ("fcntl", "pwd"):      # Windows 沒有，這裡用不到
            sys.modules.setdefault(name, types.ModuleType(name))
        self.m = m = load_ui("../sbin/surface-vault")
        self.ui = load_ui()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        m.MARK, m.OPEN, m.TRIES, m.VAULT, m.MAPPER = (os.path.join(self.dir, n) for n in ("mark", "open", "tries", "vault", "mapper"))
        os.mkdir(m.VAULT)

    def test_shared(self):
        self.assertEqual(self.m.LETTERS, self.ui.KEY_LETTERS)
        self.assertEqual((self.m.MARK == self.ui.VAULT_MARK, self.m.STATUS), (False, self.ui.VAULT_STATUS))
        key = self.m.new_key(None)["key"]
        self.assertTrue(self.m.KEY.fullmatch(key))
        self.assertEqual(self.m.tidy_key("-".join(key[i:i + 4] for i in range(0, 24, 4)).upper() + " "), key)
        self.assertNotEqual(key, self.m.new_key(None)["key"])

    def test_pin(self):
        for pin, good in (("123456", True), ("12345", False), ("1234567890123", False), ("12345a", False), ("１２３４５６", False)):
            self.assertEqual(bool(self.m.PIN.fullmatch(pin)), good, pin)
        for pin, weak in (("111111", True), ("123456", True), ("987654", True), ("135791", False), ("482913", False), ("112233", False)):
            self.assertEqual(bool(self.ui.weak_pin(pin)), weak, pin)
        saved = self.m.pin_hash("482913")
        self.assertNotIn("482913", saved)
        self.assertTrue(self.m.pin_matches("482913", saved + "\n"))
        self.assertFalse(self.m.pin_matches("482914", saved))
        self.assertFalse(self.m.pin_matches("482913", ""))      # 讀不到時不能當成正確

    def test_limit(self):
        """輸錯 5 次開始要等，越等越久；正確就重新計算，等待時就算正確也不行。"""
        now = [100.0]
        self.m.time = types.SimpleNamespace(monotonic=lambda: now[0])

        def go(good):
            try:
                self.m.guarded(lambda: good)
                return "ok"
            except self.m.Problem as e:
                return e.more["wait"]
        self.assertEqual([go(False) for _ in range(5)], [0, 0, 0, 0, 30])
        self.assertEqual(go(True), 30)
        now[0] += 31
        self.assertEqual(go(False), 60)
        now[0] += 61
        self.assertEqual([go(True), go(False)], ["ok", 0])
        for _ in range(20):
            now[0] += 1000
            last = go(False)
        self.assertEqual(last, 900)

    def test_explain(self):
        for text, kind in (("PIN querying disabled via 'headless' option.", "wrong"), ("Failed to unseal: No locks available\nPIN querying disabled", "locked"),
                           ("TPM2 device is in dictionary attack lockout mode.", "locked"), ("No TPM2 hardware discovered", "other")):
            self.assertEqual(self.m.explain(text), kind)

    def test_unlock(self):
        """加密區打開過但沒放好時，仍然要對 PIN；PIN 錯了不能放行。"""
        m, calls = self.m, []
        m.mount = m.opened = lambda: calls.append(1)
        m.vault_part = lambda: "part"
        m.attach = lambda part, pin: pin == "482913"
        with self.assertRaises(m.Problem):
            m.unlock({"pin": "482914"})
        self.assertEqual(calls, [])
        self.assertEqual(m.unlock({"pin": "482913"}), {})
        pathlib.Path(m.MAPPER).write_text("")
        calls.clear()
        for bad in ("482914", "", None):
            with self.assertRaises(m.Problem):
                m.unlock({"pin": bad})
        self.assertEqual(len(calls), 3)          # 只掛載來核對，沒有放行
        self.assertEqual(m.unlock({"pin": "482913"}), {})

    def test_setup_refuses(self):
        """條件不對時，什麼都不能動。"""
        m = self.m
        m.run = m.sh = lambda *a, **k: self.fail(a)
        good = {"pin": "482913", "key": "a" * 24}
        m.tpm = lambda: False
        for ask, text in ((good | {"pin": "1"}, "格式"), (good | {"key": "a"}, "格式"), (good, "TPM")):
            with self.assertRaisesRegex(m.Problem, text):
                m.setup(ask)
        pathlib.Path(m.MARK).write_text("UUID=1\nCLEAN=no\n")
        with self.assertRaisesRegex(m.Problem, "已經加密"):
            m.setup(good)
        self.assertEqual(m.mark(), {"UUID": "1", "CLEAN": "no"})

    def test_states(self):
        ui = self.ui
        ui.VAULT_MARK, ui.VAULT_OPEN = self.m.MARK, self.m.OPEN
        self.assertEqual(ui.vault_state(), "off")
        pathlib.Path(self.m.MARK).write_text("")
        self.assertEqual(ui.vault_state(), "locked")
        pathlib.Path(self.m.OPEN).write_text("")
        self.assertEqual(ui.vault_state(), "open")
        self.assertEqual(ui.vault_progress('{"part": 0.5, "text": "a"}'), (.5, "a"))
        self.assertEqual(ui.vault_progress("{"), (0, ""))


class Browser(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.m = m = load_ui("surface-browser")
        for name, where in (("BASE", "base"), ("APP", "base/brave"), ("NEXT", "base/brave-next"), ("PROFILE", "profile"), ("CACHE", "cache"),
                            ("FIREFOX", "base/firefox"), ("FIREFOX_PROFILE", "ff-profile"), ("FIREFOX_CACHE", "ff-cache"), ("HOME", ""),
                            ("SHARED", "srv/files"), ("STATUS", "status"), ("PID", "pid"), ("CLOSING", "closing"), ("LOG", "log/browser.log"),
                            ("LAST", "last"), ("COOL_SAVED", "saved"), ("COOL_FILE", "cool")):
            setattr(m, name, str(self.dir / where))
        m.NEED = 0
        self.ui = load_ui()

    def package(self, name="brave", mode=0o104755):
        f = io.BytesIO()
        with zipfile.ZipFile(f, "w") as z:
            for n, how in ((name, mode), ("locales/zh-TW.pak", 0o100644)):
                info = zipfile.ZipInfo(n)
                info.external_attr = how << 16
                z.writestr(info, b"#!/bin/sh")
        return f.getvalue()

    def web(self, data, digest=None, version="1.101.68"):
        self.asked = []

        def fetch(url):
            self.asked.append(url)
            body = version.encode() + b"\n" if url.endswith(".version") else data
            if url.endswith(".sha256"):
                body = f"{digest or hashlib.sha256(data).hexdigest()}  brave-browser-{version}-linux-amd64.zip\n".encode()
            r = io.BytesIO(body)
            r.headers = {"Content-Length": str(len(body))}
            return r
        self.m.fetch = fetch

    def test_install_and_remove(self):
        self.web(self.package())
        self.m.install()
        self.assertTrue(all(u.startswith(("https://versions.brave.com/", "https://github.com/brave/brave-browser/releases/")) for u in self.asked))
        self.assertEqual(self.ui.browser_version(self.m.APP), "1.101.68")
        self.assertFalse(os.path.exists(self.m.STATUS))
        self.assertEqual(os.listdir(self.m.CACHE), [])
        if os.name == "posix":
            self.assertEqual(os.stat(self.m.APP + "/brave").st_mode & 0o7777, 0o755)    # 不能有 setuid
        mine, old = (self.m.APP, self.m.PROFILE, self.m.CACHE), (self.m.FIREFOX, self.m.FIREFOX_PROFILE, self.m.FIREFOX_CACHE)
        for d in (*mine, *old):
            os.makedirs(d, exist_ok=True)
        self.m.remove()
        self.assertEqual([os.path.exists(p) for p in (*mine, *old)], [False] * 3 + [True] * 3)    # Firefox 的資料要留著
        self.assertEqual(self.ui.browser_version(self.m.APP), "")
        self.m.remove("firefox")
        self.assertEqual([os.path.exists(p) for p in old], [False] * 3)

    def test_bad_downloads(self):
        """核對不符、版本奇怪、想寫到別的地方或內容不對，都不能安裝，也不能動到原本的版本。"""
        self.web(self.package())
        self.m.install()
        for data, digest, version in ((self.package(), "1" * 64, "1.101.69"), (self.package(), None, "../x"),
                                      (self.package("../evil"), None, "1.102.1"), (self.package("/evil"), None, "1.102.1"),
                                      (self.package("x"), None, "1.102.1"), (self.package(mode=0o120777), None, "1.102.1"),
                                      (b"junk", None, "1.102.1")):
            with self.subTest(version=version, digest=digest), self.assertRaises(self.m.Problem):
                self.web(data, digest, version)
                self.m.install()
            self.assertEqual(self.ui.browser_version(self.m.APP), "1.101.68")
            self.assertFalse((self.dir / "evil").exists() or (self.dir / "base/evil").exists() or (self.dir / "base/new").exists())

    def test_update(self):
        """開著時只下載到旁邊，下次打開才換上；不降版，也不會一直重新檢查。"""
        m, mark = self.m, self.dir / "cache/checked"
        m.update()      # 還沒安裝就什麼都不做
        self.web(self.package())
        m.install()
        m.update()
        self.assertFalse(os.path.exists(m.NEXT))
        self.web(self.package(), version="1.102.5")
        m.update()
        self.assertEqual(self.asked, [])       # 剛檢查過
        os.utime(mark, (1, 1))
        m.update()
        self.assertEqual((m.version(), m.version(m.NEXT)), ("1.101.68", "1.102.5"))
        os.utime(mark, (1, 1))
        m.update()
        self.assertEqual(len(self.asked), 4)   # 已經下載好的不再下載：第一次 3 個網址，第二次只問版本
        m.swap()
        self.assertEqual((m.version(), os.path.exists(m.NEXT)), ("1.102.5", False))
        self.web(self.package(), version="1.99.9")
        os.utime(mark, (1, 1))
        m.update()
        m.swap()
        self.assertEqual(m.version(), "1.102.5")

    def test_settings(self):
        """每次打開只改需要的幾項，其他設定不動；設定檔壞掉時不能蓋掉它。"""
        m, file = self.m, self.dir / "profile/Default/Preferences"
        command = m.prepare_brave()
        self.assertIn("--force-device-scale-factor=2", command)
        self.assertIn("Downloads", json.loads(file.read_text(encoding="utf-8"))["download"]["default_directory"])
        file.write_text('{"intl": {"accept_languages": "ja"}, "mine": [1], "session": {"restore_on_startup": 5}}', encoding="utf-8")
        m.prepare_brave()
        got = json.loads(file.read_text(encoding="utf-8"))
        self.assertIs(got["brave"]["enable_window_closing_confirm"], False)     # 返回鍵要能直接關閉
        self.assertEqual((got["intl"]["accept_languages"], got["mine"], got["session"]["restore_on_startup"]), ("ja", [1], 1))
        for broken in ("{oops", '{"download": 3}', "[]"):
            file.write_text(broken, encoding="utf-8")
            m.prepare_brave()
            self.assertEqual(file.read_text(encoding="utf-8"), broken)
        m.prepare_firefox()
        text = pathlib.Path(m.FIREFOX_PROFILE, "user.js").read_text(encoding="utf-8")
        self.assertIn('user_pref("media.av1.enabled", false);', text)   # Ice Lake 沒有 AV1 硬體解碼
        for line in text.splitlines():
            self.assertRegex(line, r'^user_pref\("[\w.]+", (\d+|true|false|"[^"]*")\);$')
        for name in ("etc/firefox/policies/policies.json", "etc/brave/policies/managed/phosphor.json", "usr/local/share/surface/no-av1/manifest.json"):
            json.loads((OVERLAY / name).read_text(encoding="utf-8"))

    def test_which(self):
        """有 Brave 就用 Brave；只有 Firefox 時檔案頁還能用；指定 firefox 時不受影響。"""
        m, ran = self.m, []

        class Process:
            pid = 1

            def __init__(self, command, **kw):
                ran.append(command)

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0
        m.subprocess = types.SimpleNamespace(Popen=Process, run=lambda *a, **k: None, TimeoutExpired=TimeoutError)
        m.running = lambda: 0
        with self.assertRaises(m.Problem):
            m.open_()
        for folder, name in ((m.FIREFOX, "firefox"), (m.APP, "brave")):
            os.makedirs(folder)
            for n, text in ((name, ""), ("phosphor-version", "1.0")):
                pathlib.Path(folder, n).write_text(text)
            os.chmod(os.path.join(folder, name), 0o755)
            ran.clear()
            m.open_("file:///a")
            self.assertEqual((ran[0][0], ran[0][-1]), (os.path.join(folder, name), "file:///a"))
        ran.clear()
        m.open_("firefox")
        self.assertEqual(ran[0][0], os.path.join(m.FIREFOX, "firefox"))
        self.assertNotIn("firefox", ran[0][5:])
        self.assertFalse(any("update" in c for c in ran))

    def test_state(self):
        s = self.ui.browser_state
        self.assertEqual(s("", "")[:2], ("", "還沒有安裝"))
        self.assertEqual(s("1.101.68", "")[:2], ("on", "Brave 1.101.68"))
        self.assertEqual(s("", '{"state": "downloading", "progress": 0.5, "text": ""}')[:2], ("busy", "正在下載 50%"))
        self.assertEqual(s("", '{"state": "error", "progress": 0, "text": "壞了"}')[0::2], ("error", "壞了"))
        self.assertEqual(s("", "[]")[0], "")

    @unittest.skipUnless(shutil.which("node"), "沒有 node")
    def test_no_av1(self):
        """只擋 AV1，其他格式照原本的回答。"""
        script = (OVERLAY / "usr/local/share/surface/no-av1/no-av1.js").read_text(encoding="utf-8")
        before = """globalThis.MediaSource = class { static isTypeSupported(t) { return true; } };
globalThis.HTMLMediaElement = class { canPlayType(t) { return 'probably'; } };
globalThis.MediaCapabilities = class { decodingInfo(c) { return Promise.resolve({ supported: true }); } };
"""
        after = """
const a = 'video/mp4; codecs="av01.0.08M.08"', b = 'video/webm; codecs="vp9"', e = new HTMLMediaElement(), m = new MediaCapabilities();
Promise.all([a, b].map((t) => m.decodingInfo({ type: 'media-source', video: { contentType: t } }))).then((r) => console.log(JSON.stringify(
  [MediaSource.isTypeSupported(a), MediaSource.isTypeSupported(b), e.canPlayType(a), e.canPlayType(b), r[0].supported, r[1].supported])));
"""
        out = subprocess.run(["node", "-e", before + script + after], capture_output=True, text=True, encoding="utf-8", check=True).stdout
        self.assertEqual(json.loads(out), [False, True, "", "probably", False, True])

    def test_cool(self):
        """開著時只調低，關閉後還原；thermald 改回去時再套用，不能忘記最初的設定。"""
        m, cpu = self.m, self.dir / "cpu"
        m.CPU, m.COOL_SAVED = str(cpu), str(self.dir / "saved")
        speed, prefer = cpu / "intel_pstate/max_perf_pct", cpu / "cpu0/cpufreq/energy_performance_preference"
        for f, text in ((speed, "100"), (prefer, "balance_performance")):
            f.parent.mkdir(parents=True)
            f.write_text(text + "\n")

        def now():
            return speed.read_text().strip(), prefer.read_text().strip()
        m.cool()
        self.assertEqual(now(), ("60", "balance_power"))
        speed.write_text("90")
        m.cool()
        self.assertEqual(now(), ("60", "balance_power"))
        m.uncool()
        self.assertEqual(now(), ("100", "balance_performance"))
        self.assertFalse(os.path.exists(m.COOL_SAVED))
        speed.write_text("40")
        prefer.write_text("power")
        m.cool()
        m.uncool()
        self.assertEqual(now(), ("40", "power"))
        m.CPU = str(self.dir / "none")     # 虛擬機沒有這些設定
        m.cool()
        m.uncool()

    def test_last(self):
        last = self.ui.browser_last
        self.assertEqual(last('{"minutes": 15, "hot": 62, "busy": 18, "video": true}'),
                         [("時間", "15 分鐘"), ("最高溫度", "62 度"), ("處理器平均", "18%"), ("影片解碼", "由顯示晶片處理")])
        for line in ("", "[]", "{}", '{"minutes": 0, "hot": 50, "busy": 1, "video": false}'):
            self.assertEqual(last(line), [])


class Keyboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_ui("surface-keyboard")

    def test_layout(self):
        """每一格都剛好用到一次，而且每個字元都送得出去。"""
        for letters in (True, False):
            cells = [(row, c) for _, col, row, width in self.m.key_layout(letters) for c in range(col, col + width)]
            self.assertEqual(len(cells), len(set(cells)))
            self.assertTrue(all(0 <= c < 20 for _, c in cells))
            self.assertEqual(sum(row == 4 for row, _ in cells), 20)
            for name, *_ in self.m.key_layout(letters):
                self.assertTrue(name in self.m.CODES or name in self.m.NAMED or name in ("shift", "page", "lang", "space"), name)
        self.assertEqual(self.m.CODES["a"], (30, False))
        self.assertEqual(self.m.CODES["?"], (53, True))
        self.assertEqual(self.m.CODES["@"], (3, True))
        self.assertEqual({chr(c) for c in range(32, 127)} - set(self.m.CODES), set())

    def test_place(self):
        size = (2736, 1824)
        self.assertEqual(self.m.read_place("10 20", *size), (10, 20))
        x, y = self.m.read_place("99999 -5", *size)
        self.assertEqual((x + self.m.WIDTH, y), (2736, 0))
        for junk in ("", "a b", "1"):
            x, y = self.m.read_place(junk, *size)
            self.assertLess(y + self.m.HEIGHT, 1824)
            self.assertEqual(x, (2736 - self.m.WIDTH) // 2)
        x, y = self.m.read_place("", 1824, 2736)      # 直放時也放得下，而且在下方中間
        self.assertEqual((x, y), ((1824 - self.m.WIDTH) // 2, 2736 - self.m.HEIGHT - 32))
        self.assertGreaterEqual(x, 0)

    def test_typing(self):
        """中文模式組字、選字；大寫、數字和密碼欄位直接輸入。"""
        got = []

        class Out:
            def commit(self, text):
                if text:
                    got.append("字:" + text)

            def type(self, name):
                got.append(name)

        class Pinyin:
            preedit, words = "", []

            def press(self, name):
                if name == "space":
                    self.preedit = ""
                    return True, "你"
                if name == "delete":
                    self.preedit = self.preedit[:-1]
                    return True, ""
                if name == ",":
                    return True, "，"
                if not name.isalpha():
                    return False, ""
                self.preedit += name
                return True, ""

            def clear(self):
                self.preedit = ""
        t = self.m.Typist(Out(), Pinyin())

        def go(*names):
            got.clear()
            for n in names:
                t.press(n)
            return list(got)
        self.assertEqual(go("n", "i", "space"), ["字:你"])
        self.assertEqual(go("space", "delete", "ok", "1", ","), [" ", "delete", "ok", "1", "字:，"])
        self.assertEqual(go("n", "delete", "delete"), ["delete"])
        t.shift = 1
        self.assertEqual(go("n", "space"), ["N", " "])
        t.shift = 2
        self.assertEqual(go("a", "b"), ["A", "B"])
        t.shift = 0
        t.plain = True     # 密碼欄位
        self.assertEqual(go("n", ","), ["n", ","])
        t.language()       # 使用者自己切回中文
        self.assertTrue(t.chinese)
        t.press("n")
        t.language()
        self.assertEqual((t.chinese, t.pinyin.preedit), (False, ""))
        self.assertEqual(go("n"), ["n"])
        t = self.m.Typist(Out(), None)     # 沒有詞庫
        t.language()
        self.assertEqual(go("n", "space"), ["n", " "])

    def test_terminal(self):
        """終端機的 Ctrl 只對下一個鍵有效，而且每個按鍵都送得出去。"""
        m, got = self.m, []

        class Out:
            def commit(self, text):
                pass

            def type(self, name):
                got.append(name)

            def press(self, code, held=0):
                got.append((code, held))
        t = m.Typist(Out(), None)
        for name in ("control", "c", "c", "control", "control", "d", "control", "left"):
            t.press(name)
        self.assertEqual(got, [(m.CODES["c"][0], m.CONTROL), "c", "d", (m.NAMED["left"], m.CONTROL)])
        for _, name in m.TERMINAL_KEYS:
            self.assertTrue(name in m.CODES or name in m.NAMED or name == "control", name)

    def test_wayland(self):
        """和假的 Sway 對話：進出輸入欄位的通知，以及送出的文字和按鍵。"""
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        m, seen, asked = self.m, [], []
        event = lambda target, op, body=b"": struct.pack("=II", target, (len(body) + 8) << 16 | op) + body
        names = ["wl_seat", "zwp_input_method_manager_v2", "zwp_virtual_keyboard_manager_v1"]

        def server():
            data = b""
            while True:
                try:
                    part = b.recv(65536)
                except OSError:
                    return
                if not part:
                    return
                data += part
                while len(data) >= 8 and len(data) >= struct.unpack_from("=II", data)[1] >> 16:
                    target, word = struct.unpack_from("=II", data)
                    body, data = data[8:word >> 16], data[word >> 16:]
                    asked.append((target, word & 0xffff, body))
                    if (target, word & 0xffff) == (1, 1):
                        b.sendall(b"".join(event(2, 0, struct.pack("=I", i + 1) + m.pack_string(n) + struct.pack("=I", 1))
                                           for i, n in enumerate(names)))
                    elif (target, word & 0xffff) == (1, 0):
                        b.sendall(event(struct.unpack("=I", body)[0], 0, struct.pack("=I", 0)))
        threading.Thread(target=server, daemon=True).start()
        old = getattr(os, "memfd_create", None), getattr(socket, "send_fds", None)
        if not old[0]:      # Windows 沒有這兩個功能
            os.memfd_create = lambda name: os.open(os.devnull, os.O_WRONLY)
            socket.send_fds = lambda s, data, fds: s.sendall(b"".join(data))
            self.addCleanup(lambda: (delattr(os, "memfd_create"), old[1] and setattr(socket, "send_fds", old[1])))
        w = m.Wayland(a, lambda active, plain: seen.append((active, plain)))
        method = w.method
        w.commit("不會送出")

        def tell(*events):
            b.sendall(b"".join(events))
            time.sleep(.05)
            w.read()
        tell(event(method, 0), event(method, 4, struct.pack("=II", 0, 0)), event(method, 5))
        tell(event(method, 5))                         # 打字時的更新，不能當成換欄位
        tell(event(method, 1), event(method, 0), event(method, 4, struct.pack("=II", 0, 8)), event(method, 5))
        self.assertEqual(seen, [(True, False), (True, True)])
        asked.clear()
        w.commit("你好")
        w.type("A")
        w.shortcut("c")
        w.sync()
        self.assertEqual([x for x in asked if x[0] == method],
                         [(method, 0, m.pack_string("你好")), (method, 3, struct.pack("=I", 3))])
        keys = [(op, struct.unpack("=" + "I" * (len(d) // 4), d)[1 if op == 1 else 0:]) for t, op, d in asked if t == w.keyboard]
        self.assertEqual(keys, [(2, (1, 0, 0, 0)), (1, (30, 1)), (1, (30, 0)), (2, (0, 0, 0, 0)),
                                (2, (4, 0, 0, 0)), (1, (46, 1)), (1, (46, 0)), (2, (0, 0, 0, 0))])
        tell(event(method, 1), event(method, 5))
        self.assertEqual(seen[-1], (False, True))
        with self.assertRaises(OSError):
            tell(event(method, 6))


class Space(unittest.TestCase):
    """硬碟頁的空間分佈圖。"""
    GB = 1 << 30

    def disk(self, sizes, total=238):
        at, parts = 2048, []
        for i, (label, size, mount) in enumerate(sizes, 1):
            parts.append({"name": f"nvme0n1p{i}", "size": int(size * self.GB), "start": at, "partlabel": label, "mountpoints": [mount]})
            at += int(size * self.GB) // 512
        usb = {"name": "sda", "size": 32 * self.GB, "start": None, "partlabel": None, "mountpoints": [None],
               "children": [{"name": "sda1", "size": 32 * self.GB, "start": 2048, "partlabel": "x", "mountpoints": ["/run/media/surface/K"]}]}
        return json.dumps({"blockdevices": [usb, {"name": "nvme0n1", "size": total * self.GB, "start": None, "children": parts[::-1]}]})

    def test_map(self):
        ui, g = load_ui(), self.GB
        usage = {"/": (3 * g, 12 * g), "/srv/surface": (20 * g, 180 * g)}.get
        base = [("phosphor-esp", .5, None), ("phosphor-a", 16, None), ("phosphor-b", 16, "/")]
        total, parts = ui.disk_map(self.disk(base), usage)
        self.assertEqual(total, 238 * g)
        self.assertEqual([p[:2] for p in parts], [("boot", "開機"), ("spare", "備用系統"), ("system", "系統"), ("free", "未使用")])
        self.assertEqual((parts[2][3], parts[2][4]), ("已用 3.0 GB，共 16 GB", .2))
        self.assertLessEqual(abs(sum(p[2] for p in parts) - total), 1 << 20)       # 每一段加起來是整個硬碟
        parts = ui.disk_map(self.disk(base + [("phosphor-data", 205.49, "/srv/surface")]), usage)[1]
        self.assertEqual([p[0] for p in parts], ["boot", "spare", "system", "data"])
        self.assertEqual((parts[3][3], parts[3][4]), ("已用 20 GB，剩 180 GB", .1))
        parts = ui.disk_map(self.disk(base + [("phosphor-data", 205.49, None)]), usage)[1]
        self.assertEqual(parts[3][4], 0)          # 還沒掛載時只顯示大小
        for junk in ("", "[]", "{}", '{"blockdevices": [{"name": "x", "children": [{"start": null}]}]}'):
            self.assertEqual(ui.disk_map(junk, usage), (0, []))

    def test_widths(self):
        w = load_ui().bar_widths
        self.assertEqual(w([1, 1], 100), [50, 50])
        for sizes in ([1, 32, 32, 411], [1], [1, 1, 100000], [5, 0, 7]):
            got = w(sizes, 2500)
            self.assertTrue(2500 - len(sizes) <= sum(got) <= 2500, got)
            self.assertGreaterEqual(min(got), 16)


class Manager(unittest.TestCase):
    """「檔案」頁的動作和隨身碟。"""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.f = load_ui().files
        self.a, self.b = self.dir / "甲", self.dir / "乙"
        (self.a / "照片/內層").mkdir(parents=True)
        self.b.mkdir()
        (self.a / "照片/內層/1.jpg").write_bytes(b"x" * 3000)
        (self.a / "說明.txt").write_text("a")

    def tree(self, folder):
        return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))

    def test_copy_and_move(self):
        f = self.f
        job = f.Transfer([str(self.a / "照片"), str(self.a / "說明.txt")], str(self.b), False)
        job.run()
        self.assertEqual((job.done, job.size), (3001, 3001))
        self.assertEqual(self.tree(self.a), self.tree(self.b))
        f.Transfer([str(self.a / "說明.txt")], str(self.b), False).run()      # 同名不會蓋掉
        self.assertIn("說明 (2).txt", self.tree(self.b))
        f.Transfer([str(self.b / "說明 (2).txt")], str(self.b), True).run()    # 移到原地等於沒動
        self.assertIn("說明 (2).txt", self.tree(self.b))
        f.Transfer([str(self.a / "照片")], str(self.b), True).run()
        self.assertEqual(self.tree(self.a), ["說明.txt"])
        self.assertIn("照片 (2)/內層/1.jpg", self.tree(self.b))
        with self.assertRaises(f.Problem):
            f.Transfer([str(self.b / "照片")], str(self.b / "照片/內層"), True).run()
        self.assertIn("照片/內層/1.jpg", self.tree(self.b))

    def test_interrupted(self):
        """複製中失敗或取消：原本的還在，目的地不留半個檔案。跨裝置移動也一樣。"""
        f = self.f
        before = self.tree(self.a)
        for move, broken in ((False, OSError(28, "full")), (True, OSError(5, "io")), (True, None)):
            job = f.Transfer([str(self.a / "照片")], str(self.b), move)
            real_file, real_stat = job.file, os.stat

            def file(old, new):
                pathlib.Path(new).write_text("半個")
                if broken:
                    raise broken
                job.cancel()
                job.check()
            job.file = file

            class Other:          # 讓目的地看起來在另一個裝置
                def __init__(self, s):
                    self.st_dev = s.st_dev + 1
            f.os = types.SimpleNamespace(**{**vars(os), "stat": lambda p, **k: Other(real_stat(p, **k))})
            try:
                with self.assertRaises(f.Problem):
                    job.run()
            finally:
                f.os = os
            self.assertEqual((self.tree(self.a), self.tree(self.b)), (before, []))
        with self.assertRaises(f.Problem):       # 空間不足時不開始
            job = f.Transfer([str(self.a / "照片")], str(self.b), False)
            f.shutil = types.SimpleNamespace(**{**vars(shutil), "disk_usage": lambda p: types.SimpleNamespace(free=1000)})
            try:
                job.run()
            finally:
                f.shutil = shutil
        self.assertEqual(self.tree(self.b), [])

    def test_names(self):
        f = self.f
        for name in ("a/b", "", ".x", " a", "a ", "a.", "a:b", "字" * 70, "a\n"):
            self.assertFalse(f.valid_name(name), name)
        self.assertTrue(f.valid_name("會議紀錄 (2).pdf"))
        with self.assertRaises(f.Problem):
            f.rename(str(self.a / "說明.txt"), "照片")
        f.rename(str(self.a / "說明.txt"), "新.txt")
        f.new_folder(str(self.a), "工作")
        with self.assertRaises(f.Problem):
            f.new_folder(str(self.a), "工作")
        (self.a / ".隱藏").write_text("")
        (self.a / "10.txt").write_text("")
        (self.a / "9.txt").write_text("")
        names = [x[0] for x in f.listing(str(self.a))]
        self.assertEqual(set(names[:2]), {"工作", "照片"})
        self.assertEqual(names[2:], ["9.txt", "10.txt", "新.txt"])
        f.delete([str(self.a / "照片"), str(self.a / "新.txt")])
        self.assertEqual(self.tree(self.a), [".隱藏", "10.txt", "9.txt", "工作"])
        self.assertEqual([f.size_text(n) for n in (5, 1536, 5 << 20, 700 << 20, 3 << 40)], ["5 B", "1.5 KB", "5.0 MB", "700 MB", "3072 GB"])

    def test_places(self):
        f, d = self.f, self.dir
        (d / "srv/files").mkdir(parents=True)
        (d / "usb/KEY").mkdir(parents=True)
        (d / "usb/舊的").mkdir()
        up = {str(d / "usb/KEY")}
        get = lambda: [n for n, _ in f.places(str(d), str(d / "srv/files"), str(d / "usb"), up.__contains__)]
        self.assertEqual(get(), ["下載", "隨身碟 KEY"])
        up.add(str(d / "srv"))
        self.assertEqual(get(), ["資料碟", "隨身碟 KEY"])
        (d / "Downloads/x").write_text("")
        self.assertEqual(get(), ["資料碟", "這台 Surface 的下載", "隨身碟 KEY"])

    def test_usb(self):
        """只掛載插上的隨身碟：不碰內建硬碟、開機用的隨身碟、EFI 分割區和已經掛載的。"""
        loader = importlib.machinery.SourceFileLoader("surface_usb", str(OVERLAY / "usr/local/sbin/surface-usb"))
        m = importlib.util.module_from_spec(importlib.util.spec_from_loader("surface_usb", loader))
        with unittest.mock.patch.dict(sys.modules, {"pwd": types.ModuleType("pwd")}):
            loader.exec_module(m)

        def part(name, kind="vfat", label=None, where=None, **more):
            return {"name": name, "path": "/dev/" + name, "fstype": kind, "label": label, "parttype": "0xc", "mountpoints": [where], **more}
        disks = [part("nvme0n1", None, tran="nvme", children=[part("nvme0n1p1", "ntfs", "Windows")]),
                 part("sda", None, tran="usb", children=[part("sda1", "vfat"), part("sda2", "ext4", where="/")]),
                 part("sdb", None, tran="usb", children=[part("sdb1", "vfat", "EFI", parttype=m.ESP.upper()), part("sdb2", "exfat", "照片 1"),
                                                          part("sdb3", "ext4", "linux")]),
                 part("sdc", "ntfs", "../壞", tran="usb"), part("sdd", None, tran="usb", children=[part("sdd1", "vfat", "照片 1")]),
                 part("sde", None, tran="usb", children=[part("sde1", "vfat", "用過", m.MEDIA + "/用過"), part("sde2", "vfat")])]
        self.assertEqual(m.candidates(json.dumps({"blockdevices": disks})),
                         [("/dev/sdb2", "exfat", "照片 1"), ("/dev/sdc", "ntfs", "_壞"), ("/dev/sdd1", "vfat", "照片 1_"),
                          ("/dev/sde2", "vfat", "sde2")])


class Files(unittest.TestCase):
    def test_lf(self):
        for p in ROOT.rglob("*"):
            if p.is_file() and p.suffix not in (".png", ".ico") and not {".git", "out", "__pycache__", "bin", "obj"} & set(p.parts):
                self.assertNotIn(b"\r\n", p.read_bytes(), p)

    def test_syntax(self):
        found = list(scripts())
        self.assertGreaterEqual(len(found), 9)
        for p in found:
            r = subprocess.run([BASH, "-n", p.as_posix()], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{p}: {r.stderr}")

    def test_no_build_step_touches_real_disks(self):
        text = (ROOT / "build.sh").read_text(encoding="utf-8")
        for word in ("/dev/sd", "/dev/nvme", "losetup", "grub-install"):
            self.assertNotIn(word, text)


class Modules(unittest.TestCase):
    def test_layer_loads_first(self):
        """浮層元件要在 GTK 之前載入，否則低電量、亮度和音量提示都不會出現，而且沒有錯誤訊息。"""
        widgets = (UI / "widgets.py").read_text(encoding="utf-8")
        self.assertLess(widgets.index('CDLL("libgtk4-layer-shell'), widgets.index("import gi"))
        first = next(l for l in (UI / "app.py").read_text(encoding="utf-8").split("\n") if l.startswith(("from .", "from gi", "import gi")))
        self.assertTrue(first.startswith("from .widgets"), first)
        self.assertNotIn("gi.repository", (UI / "core.py").read_text(encoding="utf-8"))   # core 比 widgets 先載入

    def test_names_exist(self):
        """頁面分在不同檔案，用到的 core 名稱、元件和方法都要真的存在。"""
        import ast
        core, trees = load_ui(), {p.stem: ast.parse(p.read_text(encoding="utf-8")) for p in UI.glob("*.py")}
        plain = {name: {t.id for n in trees[name].body if isinstance(n, ast.Assign) for g in n.targets for t in ast.walk(g) if isinstance(t, ast.Name)}
                 | {n.name for n in trees[name].body if isinstance(n, (ast.FunctionDef, ast.ClassDef))} for name in ("mate", "draw")}
        widgets = {n.name for n in trees["widgets"].body if isinstance(n, (ast.FunctionDef, ast.ClassDef))} | {"ART", "EDGE", "PAGE", "SIDE", "Layer"}
        methods, used = [], set()
        for name, tree in trees.items():
            for n in ast.walk(tree):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "core":
                    self.assertTrue(hasattr(core, n.attr), f"{name}: core.{n.attr}")
                if name in ("companion", "faces") and isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in plain:
                    self.assertIn(n.attr, plain[n.value.id], f"{name}: {n.value.id}.{n.attr}")
                if isinstance(n, ast.ImportFrom) and n.module == "widgets":
                    self.assertLessEqual({a.name for a in n.names}, widgets, name)
            if name not in ("core", "widgets", "mate", "draw", "peer"):      # 這些不是 App 的一部分
                methods += [f.name for c in tree.body if isinstance(c, ast.ClassDef) for f in c.body if isinstance(f, ast.FunctionDef)]
                used |= {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                         and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"}
        self.assertEqual(len(methods), len(set(methods)), "不同檔案有同名的方法")
        self.assertLessEqual(used, set(methods) | {"set_child"})

    def test_no_undefined(self):
        """用到的名稱都要先定義或引用，不然打開那一頁才會出錯。"""
        import builtins
        import dis
        for p in UI.glob("*.py"):
            code = compile(p.read_text(encoding="utf-8"), p.name, "exec")
            made = {i.argval for i in dis.get_instructions(code) if i.opname in ("STORE_NAME", "STORE_GLOBAL")} | set(dir(builtins)) | {"__file__", "__name__"}
            todo = [code]
            while todo:
                c = todo.pop()
                todo += [x for x in c.co_consts if isinstance(x, types.CodeType)]
                made |= {i.argval for i in dis.get_instructions(c) if i.opname == "STORE_GLOBAL"}
                wrong = {i.argval for i in dis.get_instructions(c) if i.opname == "LOAD_GLOBAL"} - made
                self.assertEqual(wrong, set(), f"{p.name} 的 {c.co_name}")


class Flicker(unittest.TestCase):
    """鏡頭剛啟動時忽明忽暗的畫面不能顯示出來，換色彩也不能重新啟動鏡頭。"""

    def settle(self, levels, limit=2.5):
        """每秒 30 張，回傳第幾張開始顯示。"""
        s = load_ui().Settle(limit)
        for i, level in enumerate(levels):
            if s.ready(bytes([255, max(0, min(255, round(level))), 0, 255]) * 9970, 100 + i / 30):
                return i
        return None

    def test_settle(self):
        steady = [100, 101, 100, 99] * 50
        self.assertEqual(self.settle(steady), 9)
        swing = [60, 90, 130, 150, 120, 90, 80, 105, 118, 108, 97, 102]     # 曝光來回修正
        self.assertGreaterEqual(self.settle(swing + steady), len(swing) + 5)
        self.assertGreaterEqual(self.settle([2 * 1.045 ** i for i in range(85)] + [84] * 50), 75)    # 從全黑慢慢調亮，到時間就顯示
        self.assertGreaterEqual(self.settle([5] * 200), 74)                 # 房間真的很暗，也不能永遠不顯示
        self.assertEqual(self.settle([80, 130] * 100), 75)
        self.assertEqual(self.settle([80, 130] * 100, 1.5), 45)

    def test_color_without_restart(self):
        with unittest.mock.patch.dict(sys.modules), unittest.mock.patch.object(sys, "path", [str(UI.parent), str(ROOT / "tests"), *sys.path]):
            import fakegtk
            fakegtk.install()
            from phosphor import camera, core
        started, colors = [], []

        class Source:
            def find_property(self, name):
                return True

            def set_property(self, name, value):
                if name == "saturation":
                    colors.append(value)

        class Pipeline:
            def set_state(self, state):
                started.append(state)
        gst = types.SimpleNamespace(State=types.SimpleNamespace(PLAYING="play", NULL="stop"), ElementFactory=types.SimpleNamespace(make=lambda n: Source()))
        core.camera_pipeline = lambda *a: Pipeline()
        with tempfile.TemporaryDirectory() as d:
            core.CAMERA_FILE = os.path.join(d, "camera")
            page = camera.Camera()
            page.camera = {"gst": gst, "names": ["CAMF", "CAMR"], "index": 0, "size": 0, "color": 0, "pipeline": None, "tried": 0,
                           "note": fakegtk.Widget(), "choices": {"size": [fakegtk.Widget(), fakegtk.Widget()]}}
            page.start_camera()
            page.set_camera("color", 1)
            self.assertEqual((started, colors), (["play"], [1.0, 1.3]))
            self.assertEqual(core.read_line(core.CAMERA_FILE), "CAMF 1")
            page.set_camera("size", 0)           # 本來就是這個大小，不必重新啟動
            page.set_camera("index", 1)
            self.assertEqual((started, colors[-1]), (["play", "stop", "play"], 1.3))


class _Pages:
    """用假的 GTK 打開頁面。"""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tests"))
        cls.addClassCleanup(sys.path.remove, str(ROOT / "tests"))
        cls.saved, cls.tmp = dict(sys.modules), tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        spec = importlib.util.spec_from_file_location("preview_ui", ROOT / "tools/preview-ui.py")
        cls.preview = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.preview)
        cls.scenes = cls.preview.fakeapp.SCENES

    @classmethod
    def tearDownClass(cls):
        for name in set(sys.modules) - set(cls.saved):
            if name.split(".")[0] in ("gi", "phosphor", "fakeapp", "fakegtk"):
                del sys.modules[name]

    def fake(self, tall=False):
        return self.preview.fakeapp.Fake(tempfile.mkdtemp(dir=self.tmp.name), tall)


class Layout(_Pages, unittest.TestCase):
    """走過每一頁，橫放和直放都要打得開，而且照同一套版面規則。"""

    def test_pages(self):
        for name in self.scenes:
            with self.subTest(name):
                fake = self.fake()
                page = fake.open(name)
                across = self.preview.draw(page)
                side = next((w for w in page.walk() if "side" in w.css), None)
                if side and not name.startswith(("主畫面", "電源")):
                    content = side.parent.kids[0]
                    for w in content.walk():      # 內容裡的按鈕和卡片至少排成兩欄，不能拉滿整排
                        if type(w).__name__ in ("Button", "ToggleButton") and "icon" not in w.css or "card" in w.css:
                            up, rows = w.parent, False
                            while up is not content and not rows:
                                rows, up = type(up).__name__ == "Grid" and max(c.cell[0] for c in up.kids) > 0 or up.k.get("homogeneous"), up.parent
                            self.assertTrue(rows, w.texts())
                big = [w for w in page.walk() if "go" in w.css and w.k.get("visible", True)]
                self.assertLessEqual(len(big), 1, "主要按鈕只能有一個")
                if big and side:      # 而且在面板的最下面
                    w = big[0]
                    while w is not side:
                        self.assertIs([k for k in w.parent.kids if k.k.get("visible", True)][-1], w)
                        w = w.parent
                fake.app.set_tall(True)       # 開著的時候轉向，要和直放時才打開一樣
                fresh = self.fake(True)
                clean = lambda text: re.sub(r"\d\d:\d\d| rising", "", text)       # 時間，以及只有剛打開時才有的動畫
                self.assertEqual(clean(self.preview.draw(fake.win.get_child())), clean(self.preview.draw(fresh.open(name))))
                fake.app.set_tall(False)
                self.assertEqual(clean(self.preview.draw(fake.win.get_child())), clean(across))

    def test_power_key(self):
        """主畫面和輸入 PIN 的畫面：熄屏；其他頁面和彈窗：先回主畫面；熄屏後自己不會亮，碰了才亮。"""
        fake = self.fake()
        core, app, idle = fake.core, fake.app, []
        core.sleep_now = lambda: not idle.append(1)
        app.idle = lambda: 9
        dark = lambda: [r[1] for r in fake.ran if r[0] == "surface-brightness"]
        for name in ("菜單", "電源", "檔案"):
            fake.open(name)
            app.power_key()
            fake.flush()
            self.assertTrue(app.live and not app.popup, name)
            self.assertEqual(dark(), [], name)
        app.busy, app.kind = 1, "stream"       # 正在連線
        app.power_key()
        fake.flush()
        self.assertEqual(dark(), [])
        app.busy = 0
        app.power_key()
        fake.flush()
        self.assertEqual((dark(), app.live, app.auto.blank), (["off"], None, True))
        app.power_key()                         # 喚醒時的那一下不會又熄屏
        for _ in range(3):
            app.decide(True)                    # 主電腦一直在線，也不能自己亮起來
            fake.flush()
        self.assertEqual(dark(), ["off"])
        app.idle = lambda: 0
        app.auto.step(0, False, 9, None, True, True)
        core.write_line(core.AUTO_FILE, "off")
        app.decide(True)
        fake.flush()
        self.assertEqual(dark()[1:2], ["on"])
        self.assertTrue(app.live or app.trail[-1:] == ["鎖定"])
        core.sleep_now = lambda: False          # 沒有把握叫得醒就不熄屏
        fake.ran.clear()
        fake.open("鎖定")
        app.auto.blank = False
        app.power_key()
        fake.flush()
        self.assertEqual(dark(), [])
        core.sleep_now = lambda: True
        app.power_key()
        fake.flush()
        self.assertEqual(dark(), ["off"])

    def test_quality_width(self):
        """換畫質時只有說明會變，不能撐開面板：要放得進直放時的半邊（744），而且可以縮短。"""
        for tall in (False, True):
            fake = self.fake(tall)
            home = fake.open("主畫面")
            detail = next(w for w in home.walk() if "detail" in w.css)
            self.assertIn("ellipsize", detail.k)
            for (key, name, _), size in zip(fake.core.QUALITY, ("1824 × 1216", "2736 × 1824", "2736 × 1824", "2736 × 1824")):
                home.click(name)
                text = detail.get_label()
                self.assertEqual(fake.core.read_quality(), key)
                self.assertTrue(text.startswith(" × ".join(reversed(size.split(" × "))) if tall else size), text)
                self.assertLess(sum(34 if ord(c) > 0x2e80 else 21 for c in text), 744, text)

    def test_menu_direction(self):
        fake = self.fake()
        menu = fake.open("菜單")
        self.assertNotIn("自動", menu.texts())      # 沒有感應器就不提供
        menu.click("直放")
        fake.flush()
        self.assertEqual((fake.core.direction(), fake.ran[-1]), ("90", ["surface-rotate", "90"]))
        menu.click("橫放")
        fake.flush()
        self.assertEqual((fake.core.direction(), fake.ran[-1]), ("off", ["surface-rotate", "normal"]))
        fake.core.tilt_sensor = lambda *a: "x"
        fake.ran.clear()
        fake.open("菜單").click("自動")
        fake.flush()
        self.assertEqual(fake.core.direction(), "auto")
        self.assertNotIn("surface-rotate", [r[0] for r in fake.ran])

    def test_follow(self):
        """自動：連續兩次感應到同一個方向才轉；平放不動；串流中不轉。"""
        fake = self.fake()
        fake.open("主畫面")
        app, ways = fake.app, iter(["90", "normal", "90", "90", "90", None, None])
        fake.core.write_line(fake.core.PORTRAIT_FILE, "auto")
        fake.core.read_tilt = lambda: next(ways)
        fake.ran.clear()
        turns = lambda: [r[1] for r in fake.ran if r[0] == "surface-rotate"]
        for want in ([], [], [], ["90"], ["90"], ["90"], ["90"]):
            app.follow()
            fake.flush()
            if turns():
                fake.core.write_line(fake.core.TURN_FILE, "90")
            self.assertEqual(turns(), want)
        app.busy, app.kind = 1, "pair"
        app.follow()          # 再讀一次就會用完而出錯
        self.assertEqual(fake.queue, [])

    def test_tilt(self):
        ui = load_ui()
        self.assertEqual([ui.tilt_way(*v) for v in ((0, -980, -100), (20, -600, -770), (970, 30, 50), (-950, -60, 200), (10, -20, -980), (0, 980, 0), (700, -690, 0))],
                         ["normal", "normal", "270", "90", None, None, None])
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(ui.read_tilt(d))
            for i, name in enumerate(("als", "accel_3d")):
                p = pathlib.Path(d, f"iio_device{i}")      # Windows 的檔名不能有冒號
                p.mkdir()
                (p / "name").write_text(name + "\n")
            self.assertIsNone(ui.read_tilt(d))          # 讀不到數字時當作沒有
            for a, v in zip("xyz", (-950, 10, 40)):
                (p / f"in_accel_{a}_raw").write_text(f"{v}\n")
            self.assertEqual(ui.read_tilt(d), "90")

    @unittest.skipUnless(shutil.which("bash"), "需要 bash")
    def test_sensor_retry(self):
        """感應器沒出現時重新綁定一次；沒有這個裝置或已經正常就什麼都不做。"""
        script = (OVERLAY / "usr/local/sbin/surface-sensor").as_posix()
        for device, name, want in (("0x34fc", "als", True), ("0x34fc", "accel_3d", False), ("0x1111", "als", False)):
            with self.subTest(device + name), tempfile.TemporaryDirectory() as d:
                d = pathlib.Path(d)
                dev, drv, iio = d / "pci/devices/dev0", d / "pci/drivers/intel_ish_ipc", d / "iio/iio_device0"
                for p in (dev, drv, iio):
                    p.mkdir(parents=True)
                (dev / "vendor").write_text("0x8086\n", newline="\n")
                (dev / "device").write_text(device + "\n", newline="\n")
                (iio / "name").write_text(name + "\n", newline="\n")
                subprocess.run(["bash", "-c", 'PCI="$1/pci" IIO="$1/iio" PAUSE=0 bash "$2"', "_", d.as_posix(), script], check=True, capture_output=True)
                self.assertEqual((drv / "bind").exists(), want)


class BrowserPage(unittest.TestCase):
    """用假的 GTK 走過「瀏覽器」頁：安裝、進度、打開、移除，以及留著的 Firefox。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = tmp.name
        with unittest.mock.patch.dict(sys.modules), unittest.mock.patch.object(sys, "path", [str(UI.parent), str(ROOT / "tests"), *sys.path]):
            import fakegtk
            fakegtk.install()
            from phosphor import core, storage
        self.gtk, self.core = fakegtk, core
        fakegtk.timers.clear()
        for name in ("BROWSER_APP", "FIREFOX_APP", "BROWSER_STATUS", "BROWSER_LAST", "COOL_FILE", "DISK_STATUS"):
            setattr(core, name, os.path.join(d, name))
        core.browser_version.__defaults__ = (core.BROWSER_APP,)
        self.ran, self.waiting, self.sessions = [], [], []
        core.run = lambda args, **k: (self.ran.append(args[1:]), (True, ""))[1]
        test = self

        class Page(storage.Storage):
            adding = False

            def page(self, title, area, side=(), foot=()):
                self.win = fakegtk.Widget()
                self.win.top = True
                for w in (area, *side, *foot):
                    self.win.append(w)

            def background(self, work, done):
                test.waiting.append(lambda: done(work()))

            def home(self):
                pass

            def session(self, *args):
                test.sessions.append(args)
        self.app = Page()

    def have(self, app, version):
        os.makedirs(app, exist_ok=True)
        pathlib.Path(app, "phosphor-version").write_text(version)

    def status(self, **got):
        pathlib.Path(self.core.BROWSER_STATUS).write_text(json.dumps({"progress": 0, "text": "", **got}), encoding="utf-8")
        self.gtk.tick()

    def test_install(self):
        app = self.app
        app.browser_page()
        self.assertNotIn("打開原本的 Firefox", app.win.texts())
        app.win.click("安裝 Brave")
        self.assertIn("正在準備下載…", app.win.texts())
        self.status(state="downloading", progress=.5)
        self.assertIn("正在下載 Brave…", app.win.texts())
        self.status(state="downloading", progress=.6)
        self.assertAlmostEqual(app.browser_bar.k["fraction"], .54)
        os.remove(self.core.BROWSER_STATUS)
        self.have(self.core.BROWSER_APP, "1.101.68")
        self.waiting.pop()()
        self.assertEqual(self.ran, [["install"]])
        self.assertIn("版本 1.101.68", app.win.texts())
        app.win.click("打開瀏覽器")
        self.assertEqual(self.sessions, [("browser",)])
        app.win.click("移除 Brave")
        self.assertEqual(self.waiting, [])      # 第一次只是確認
        app.win.click("再按一次移除，書籤和登入也會刪除")
        self.assertIn("正在移除…", app.win.texts())
        self.waiting.pop()()
        self.assertEqual(self.ran[-1], ["remove"])

    def test_failed(self):
        self.app.browser_page()
        self.app.win.click("安裝 Brave")
        self.status(state="error", text="空間不足")
        self.core.run = lambda *a, **k: (False, "空間不足")
        self.waiting.pop()()
        self.assertEqual({"空間不足", "安裝 Brave"} - set(self.app.win.texts()), set())

    def test_firefox_kept(self):
        self.have(self.core.FIREFOX_APP, "153.9.0")
        self.app.browser_page()
        self.assertIn("安裝 Brave", self.app.win.texts())
        self.app.win.click("打開原本的 Firefox")
        self.assertEqual(self.sessions, [("browser", "firefox")])
        self.app.win.click("移除 Firefox")
        self.app.win.click("再按一次移除，書籤和登入也會刪除")
        self.assertIn("正在移除…", self.app.win.texts())
        self.waiting.pop()()
        self.assertEqual(self.ran, [["remove", "firefox"]])

    def test_cool_and_last(self):
        self.have(self.core.BROWSER_APP, "1.101.68")
        pathlib.Path(self.core.BROWSER_LAST).write_text('{"minutes": 15, "hot": 62, "busy": 18, "video": true}')
        self.app.browser_page()
        self.assertLessEqual({"最高溫度", "62 度", "由顯示晶片處理"}, set(self.app.win.texts()))
        toggle = next(w for w in self.app.win.walk() if "toggled" in w.handlers)
        self.assertTrue(toggle.get_active())
        toggle.set_active(False)
        self.assertEqual(self.core.read_line(self.core.COOL_FILE), "off")


class Together(_Pages, unittest.TestCase):
    """陪伴模式：資料、畫面切換、送給主電腦的要求，以及熄屏和鎖定之後的行為。"""

    def start(self, *a, **k):
        fake = self.fake()
        self.sent = fake.helper.sent
        self.preview.fakeapp.companion(*a, **k)(fake)
        self.sent.clear()
        return fake, fake.app, fake.app.duo

    def shows(self, fake, *texts):
        self.assertLessEqual(set(texts), set(fake.win.texts()))

    def test_run(self):
        """一場遊戲：卡頓變成山、溫度和最卡的一刻，結束後存成報告，重新打開也讀得到。"""
        _, app, _ = self.start()
        mate = sys.modules["phosphor.mate"]
        run = mate.Run("範例", "game", 0, "ok", 1000)
        for s in range(200):
            bad = s == 130
            run.add({"gpu": 90, "heat": 88 if s >= 120 else 70, "fps": 40 if bad else 140, "gaps": [7.2, 90 if bad else 7.4]}, 1000.5 + s)
        self.assertEqual((run.worst, run.peak), ((40, 2, 10), (88, 2, 0)))
        self.assertEqual((len(run.rows), run.heats), (4, [70, 70, 88, 88]))
        self.assertGreater(run.rows[2][21], .6)
        self.assertLess(max(run.rows[0]), .07)
        made = run.report(1200)
        self.assertEqual((made["minutes"], made["first"], made["fps"]), (3, 0, 140))
        self.assertAlmostEqual(mate.unpack(made["rows"][2])[21], run.rows[2][21], delta=.02)
        book = mate.Notebook(os.path.join(self.tmp.name, "book.json"))
        book.report, book.games = made, {"game": "密碼 1", "empty": " "}
        book.save()
        again = mate.Notebook(book.path)
        self.assertEqual((again.report["worst"], again.games), ([40, 2, 10], {"game": "密碼 1"}))
        self.assertIsNone(mate.Run("x", "x", 0, "ok", 0).report(30))       # 剛開就關掉，不算一場
        rows, heats, step = mate.squeeze([[0, i] for i in range(250)], list(range(250)), 110)
        self.assertEqual((len(rows), step, heats[0], rows[-1][1]), (84, 3, 2, 249))
        quiet = mate.Run("x", "x", 0, "denied", 0)                          # 讀不到 FPS 時畫顯示卡用量
        quiet.add({"gpu": 50}, 3.5)
        self.assertEqual(quiet.rows[0][6:8], [.4, .4])

    def test_book(self):
        """壞掉的存檔不能讓畫面打不開；過了的倒數日不顯示。"""
        mate = (self.start(), sys.modules["phosphor.mate"])[1]
        path = pathlib.Path(self.tmp.name, "bad.json")
        for text in ("{", "[]", '{"todos": [1, ["a"], ["b", 1]], "days": [["x", "不是日期"]], "report": 3}'):
            path.write_text(text, encoding="utf-8")
            book = mate.Notebook(str(path))
        self.assertEqual((book.todos, book.days, book.report), ([["b", True]], [], None))
        import datetime
        day = datetime.date(2027, 1, 2)
        for name, after in (("舊的", -1), ("今天", 0), ("以後", 30), ("明天", 1)):
            book.add_day(name, day + datetime.timedelta(after), day)
        self.assertEqual([(n, left) for n, _, left in book.coming(day)], [("今天", 0), ("明天", 1), ("以後", 30)])

    def test_timer(self):
        """看別的頁面或螢幕黑著時也會走完，提醒一次。"""
        fake, app, _ = self.start(card="timer")
        fake.win.click("5")
        fake.win.click("開始")
        fake.clock += 100
        app.mate_second()
        self.shows(fake, "03:20", "計時中", "暫停")
        fake.win.click("暫停")
        fake.clock += 1000
        app.mate_second()
        self.shows(fake, "03:20", "已暫停")
        fake.win.click("繼續")
        app.home()
        fake.clock += 199
        app.mate_second()
        self.assertNotIn("timer", app.floats)
        fake.clock += 1
        app.mate_second()
        self.assertIn("timer", app.floats)
        app.float_off("timer")
        app.mate_second()
        self.assertNotIn("timer", app.floats)

    def test_stopwatch(self):
        """正計時只有數字，和倒計時各走各的；看別張卡片時，圖示換成正在走的那個。"""
        fake, app, _ = self.start(card="timer")
        fake.win.click("正計時")
        self.shows(fake, "00:00", "開始")
        self.assertFalse({"5", "自訂", "25 分鐘"} & set(fake.win.texts()))
        fake.win.click("開始")
        fake.clock += 3700
        app.mate_second()
        self.shows(fake, "1:01:40", "暫停", "重設")
        app.mate_pick("card", "todo")
        self.shows(fake, "1:01:40")
        app.mate_pick("card", "timer")                 # 回來還是正計時
        fake.win.click("暫停")
        fake.clock += 50
        app.mate_second()
        self.shows(fake, "1:01:40", "繼續")
        fake.win.click("倒計時")
        self.shows(fake, "25:00", "25 分鐘")
        fake.win.click("正計時")
        fake.win.click("重設")
        self.shows(fake, "00:00", "開始")

    def test_custom_length(self):
        """自訂時長：按住箭頭連續跳，超過就從頭，全部是 0 不能設定。"""
        fake, app, _ = self.start(card="timer")
        press = lambda tip, n=1: [next(w for w in fake.win.walk() if w.k.get("tooltip_text") == tip).controllers[-1].emit(e, 0, 0)
                                  for _ in range(n) for e in ("drag-begin", "drag-end")]
        fake.win.click("自訂")
        press("分減一", 25)
        self.shows(fake, "至少 1 秒")
        press("分減一")
        press("秒加一", 30)
        press("時加一")
        self.shows(fake, "1 小時 59 分 30 秒")
        fake.win.click("設定")
        self.shows(fake, "1:59:30", "開始")
        fake.win.click("開始")
        fake.clock += 7170
        app.mate_second()
        self.assertIn("1 小時 59 分 30 秒到了", app.floats["timer"].texts())
        mate = sys.modules["phosphor.mate"]
        self.assertEqual([mate.span_text(n) for n in (1500, 210, 3600, 45)], ["25 分鐘", "3 分 30 秒", "1 小時", "45 秒"])

    def test_lyrics(self):
        mate = (self.start(), sys.modules["phosphor.mate"])[1]
        lines = mate.parse_lyrics("[ar:某人]\n[00:12.50]第一句\n[00:20][01:20.1]副歌\n[00:15]\n[00:16]\n沒有時間的")
        self.assertEqual(lines, [(12.5, "第一句"), (15, "♪"), (20, "副歌"), (80.1, "副歌")])
        self.assertEqual([mate.line_at(lines, t) for t in (0, 12.4, 19, 20, 500)], [0, 0, 1, 2, 3])
        asked = []

        def fetch(what, **q):
            asked.append((what, q))
            return [{"duration": 300, "syncedLyrics": "[00:01]現場版"}, {"duration": 241, "syncedLyrics": "[00:01]對的"}, {"duration": 242, "syncedLyrics": None}, 5]
        self.assertEqual(mate.find_lyrics("歌", "人", 242, fetch), [(1, "對的")])
        self.assertEqual(asked, [("search", {"track_name": "歌", "artist_name": "人"})])
        self.assertEqual(mate.find_lyrics("歌", "人", 100, fetch), [])
        for wrong in (OSError, ValueError):
            self.assertEqual(mate.find_lyrics("歌", "人", 242, unittest.mock.Mock(side_effect=wrong)), [])
        self.assertEqual(mate.find_lyrics("歌", "人", 242, lambda *a, **k: {"error": 1}), [])

    def test_climb(self):
        """遊戲頁的數字跟著線往上推：不會疊到山、不會超出上緣，也不會忽大忽小。"""
        draw = (self.start(), sys.modules["phosphor.draw"])[1]
        for tall, most, stage in ((False, 20, 1280), (True, 16, 2192)):
            spots = [draw.climb(n, tall) for n in range(1, most + 1)]
            for top, size, bottom in spots:
                self.assertLessEqual(bottom + 218 + size * .872, stage + 1)
                self.assertGreaterEqual(bottom, stage - top + draw.PEAK + 8)
            self.assertEqual([s[1] for s in spots], sorted((s[1] for s in spots), reverse=True))
            self.assertEqual([s[2] for s in spots], sorted(s[2] for s in spots))

    def test_faces(self):
        """「自動」跟著主電腦：遊戲優先，結束後是報告，再來是媒體，都沒有就是時鐘；自己選的不會被換掉。"""
        fake, app, duo = self.start("music")
        self.assertEqual(duo["face"], "music")
        fake.hear("game", name="範例遊戲", id="game", played=70, fps="denied")
        self.assertEqual(duo["face"], "game")
        self.shows(fake, "範例遊戲　已經玩了 1 分", "%　顯示卡")
        fake.hear("stats", **self.preview.fakeapp.STATS)
        fake.hear("game", name=None)
        self.assertEqual(duo["face"], "report")
        app.mate_done_report()
        self.assertEqual(duo["face"], "music")
        media = {**app.mate.media, "playing": False}
        fake.hear("media", **media)
        fake.clock += 59
        app.mate_second()
        self.assertEqual(duo["face"], "music")
        fake.clock += 1
        app.mate_second()
        self.assertEqual(duo["face"], "clock")
        fake.win.click("遊戲")
        self.assertEqual(duo["face"], "report")           # 沒有在玩就看上一場
        fake.hear("media", **{**media, "playing": True})
        self.assertEqual(duo["face"], "report")
        fake.win.click("自動")
        self.assertEqual(duo["face"], "music")
        fake.hear("down")
        self.assertEqual(duo["face"], "clock")
        self.shows(fake, "主電腦沒有連上")

    def test_swipe(self):
        fake, app, duo = self.start("game")
        app.mate_swipe(-200, 0, "sheet")
        self.assertEqual((duo["face"], duo["tool"]), ("game", "control"))
        app.mate_swipe(200, 0, "sheet")
        app.mate_swipe(200, 0, "sheet")
        self.assertEqual(duo["tool"], "time")
        app.mate_swipe(-200, 0)
        self.assertEqual((duo["face"], duo["pick"]), ("quiet", "media"))
        app.mate_swipe(-200, 0)
        self.assertEqual((duo["face"], duo["pick"]), ("clock", "clock"))
        self.assertTrue(duo["faces"][1].get_active())
        app.mate_swipe(0, -200)
        self.assertTrue(duo["open"])
        app.mate_swipe(-200, 0)                             # 啟動台開著時不換頁
        self.assertEqual(duo["pick"], "clock")
        app.mate_swipe(0, 200)
        self.assertFalse(duo["open"])

    def test_control(self):
        fake, app, duo = self.start("game", tool="control")
        fake.win.click("麥克風開著")
        self.shows(fake, "已靜音")
        fake.win.click("+")
        fake.win.click("截圖")
        self.shows(fake, "65", "正在截圖…")
        self.assertEqual(self.sent, [{"do": "mute", "to": 1}, {"do": "volume", "to": 65}, {"do": "shot"}])
        fake.hear("done", do="shot", ok=True)
        self.shows(fake, "已截圖")
        fake.hear("audio", volume=3, muted=None)
        self.shows(fake, "沒有麥克風", "3")
        fake.win.click("−")
        self.assertEqual(self.sent[-1], {"do": "volume", "to": 0})
        app.mate_pick("tool", "time")
        fake.win.click("15 分")
        fake.clock += 14 * 60
        app.mate_second()
        self.shows(fake, "還可以玩", "1 分")
        fake.clock += 60
        app.mate_second()
        self.shows(fake, "說好的時間到了")

    def test_media(self):
        """轉唱片一圈是 30 秒，點一下暫停；影片的長條拖到哪裡就跳到哪裡。"""
        fake, app, duo = self.start("music")
        begin, move, end = duo["disc"]
        draw = sys.modules["phosphor.draw"]
        x, y = draw.CENTER
        begin(None, x + 300, y)
        for dx, dy in ((-300, 300), (-600, 0), (-300, -300), (0, 0)):       # 順時針一圈
            move(None, dx, dy)
        self.shows(fake, "2:09")
        end()
        self.assertEqual(self.sent, [{"do": "seek", "to": 129}])
        begin(None, x + 300, y)
        end()
        self.assertEqual(self.sent[-1], {"do": "play"})
        self.assertFalse(app.mate.media["playing"])
        fake, app, duo = self.start("video")
        begin, move, end = duo["disc"]
        begin(None, 1256, 50)
        self.shows(fake, "12:05")
        move(None, 5000, 0)
        end()
        self.assertEqual(self.sent, [{"do": "seek", "to": 1450}])
        fake.hear("done", do="seek", ok=False)
        self.assertIn("mate", app.floats)

    def test_words_off_by_default(self):
        """沒有打開就不能把歌名送出去；打開後換歌才查，查到時已經換歌就不顯示。"""
        fake, app, duo = self.start("music")
        mate, asked = sys.modules["phosphor.mate"], []
        mate.find_lyrics = lambda *a: asked.append(a) or [(0, "第一句"), (200, "最後")]
        fake.flush()
        self.assertEqual((asked, fake.queue), ([], []))
        fake.win.click("顯示歌詞")
        fake.flush()
        self.assertEqual(asked, [("歌曲名稱", "演出者", 242)])
        self.shows(fake, "第一句")
        song = {**app.mate.media, "title": "下一首"}
        fake.hear("media", **song)
        self.assertNotIn("第一句", fake.win.texts())
        fake.hear("media", **{**song, "title": "再下一首"})
        late = fake.queue.pop(0)
        late[1](late[0]())
        self.assertEqual(app.mate.words, [])
        fake.flush()
        self.shows(fake, "第一句")
        fake.hear("media", **{**song, "title": "影片", "kind": "video"})
        self.assertEqual(len(asked), 3)

    def test_launcher(self):
        fake, app, duo = self.start()
        app.mate_open()
        fake.win.click("音樂")
        self.assertEqual(self.sent, [{"do": "run", "id": "2"}])
        self.shows(fake, "正在打開…")
        fake.win.click("新增")
        self.assertEqual(self.sent[-1], {"do": "edit"})
        fake.win.click("Surface")
        self.shows(fake, "延伸螢幕", "瀏覽器", "檔案", "終端機")
        fake.hear("down")                       # 主電腦離線就只剩 Surface 自己的
        self.shows(fake, "延伸螢幕")
        fake.win.click("檔案")
        fake.flush()
        self.assertEqual((app.mated, fake.helper.on, app.duo), (False, False, None))

    def test_typing(self):
        """碰到輸入欄位才叫出鍵盤，內容往上縮；寫完就收起來並存檔。寫字的時候畫面不能被換掉。"""
        fake, app, duo = self.start(card="note")
        pad = next(w for w in fake.win.walk() if type(w).__name__ == "TextView")
        focus = pad.controllers[-1]
        self.assertNotIn(["surface-keyboard"], fake.ran)
        focus.emit("enter")
        self.assertIn(["surface-keyboard"], fake.ran)
        self.assertFalse(duo["foot"].k["visible"])
        pad.k["buffer"].set_text("新的便箋")
        fake.hear("game", name="範例遊戲", id="game", played=0, fps="ok")
        self.assertEqual(duo["face"], "clock")
        focus.emit("leave")
        self.assertTrue(duo["foot"].k["visible"])
        self.assertIn("新的便箋", pathlib.Path(app.mate.book.path).read_text(encoding="utf-8"))
        app.mate_second()
        self.assertEqual(duo["face"], "game")

    def test_days(self):
        fake, app, _ = self.start(card="days")
        fake.win.click("新增倒數日")
        save = next(w for w in fake.win.walk() if w.get_label() == "加入" and "main" in w.css)
        self.assertFalse(save.k["sensitive"])            # 還沒有名稱
        entry = next(w for w in fake.win.walk() if type(w).__name__ == "Entry")
        entry.set_text("考試")
        self.assertTrue(save.k["sensitive"])
        fake.win.click("加入")
        self.shows(fake, "考試", "1")
        next(w for w in fake.win.walk() if w.k.get("tooltip_text") == "刪除").emit("clicked")
        fake.win.click("確定刪除")
        self.assertNotIn("考試", fake.win.texts())
        self.shows(fake, "旅行", "13")

    def test_leave_and_blank(self):
        """連著主電腦就一直亮著；沒連上才會熄屏，亮起來或主電腦開機時回到陪伴模式。自己按電源鍵則回主畫面。"""
        fake, app, _ = self.start(card="days")
        core, now = fake.core, [0]
        app.lock = lambda: None                  # 熄屏後不用再輸入 PIN
        core.time.monotonic = lambda: now[0]
        link = sys.modules["phosphor.link"]
        link.time = core.time
        app.idle = lambda: now[0]
        lit = lambda: [r[1] for r in fake.ran if r[0] == "surface-brightness"]

        def wait(seconds, online):
            for _ in range(int(seconds / 5)):
                now[0] += 5
                app.decide(online)
                fake.flush()
        wait(3600, True)
        self.assertEqual((lit(), app.auto.blank), ([], False))
        fake.hear("down")
        wait(590, True)                          # Apollo 還在線也不能自動跳去串流
        self.assertEqual((lit(), app.busy), ([], 0))
        wait(20, True)
        self.assertEqual((lit(), app.auto.blank, app.duo, app.mated), (["off"], True, None, True))
        fake.hear("up", name="MAIN-PC")
        fake.flush()
        self.assertEqual((lit(), app.auto.blank, app.duo["card"]), (["off", "on"], False, "days"))
        fake.hear("down")
        wait(620, False)
        app.idle = lambda: 0
        app.decide(False)
        fake.flush()
        self.assertEqual((lit()[-1], app.duo["card"]), ("on", "days"))
        app.power_key()
        self.assertTrue(app.live)
        self.assertEqual((app.mated, fake.helper.on), (False, False))
        fake.hear("game", name="範例遊戲", id="game", played=0, fps="ok")      # 還在路上的資料
        self.assertIsNone(app.mate.run)

    def test_entry(self):
        """主畫面選「陪伴」後，同一個「連線」進入陪伴模式；自動連線也跟著選擇。自己離開後不會又自動進去。"""
        fake = self.fake()
        app, core, now = fake.app, fake.core, [0]
        home = fake.open("主畫面")
        home.click("陪伴")
        self.assertEqual(core.read_line(core.MODE_FILE), "companion")
        home.click("連線")
        self.assertEqual((app.duo["face"], app.busy), ("clock", 0))
        app.power_key()
        self.assertTrue(app.live)
        core.time.monotonic = lambda: now[0]
        sys.modules["phosphor.link"].time = core.time
        app.idle = lambda: now[0]

        def wait(seconds, online):
            for _ in range(int(seconds / 5)):
                now[0] += 5
                app.decide(online)
                fake.flush()
        wait(60, True)
        self.assertFalse(app.mated)
        wait(60, False)
        fake.helper.paired = False                      # 沒配對就不自動進去
        wait(60, True)
        self.assertFalse(app.mated)
        wait(900, False)                                # 熄屏後主電腦開機：亮起來並進入
        fake.helper.paired = True
        self.assertEqual((app.auto.blank, app.mated), (True, False))
        self.assertTrue(app.locked)
        wait(30, True)                                  # 熄屏後要輸入 PIN 的話，不會自己亮起來
        self.assertEqual((app.auto.blank, app.mated), (True, False))
        app.locked = False
        fake.ran.clear()
        wait(10, True)
        self.assertEqual((app.auto.blank, app.mated, app.busy), (False, True, 0))
        self.assertIn(["surface-brightness", "on"], fake.ran)
        app.home()
        fake.app.win.click("延伸螢幕")
        fake.app.win.click("連線")
        self.assertEqual((core.companion(), app.kind, app.mated), (False, "stream", False))

    def test_wake(self):
        """在陪伴模式裡熄屏後，主電腦連上也要碰得亮；停在輸入 PIN 的畫面時照常熄屏。"""
        for pin in (False, True):
            fake, app, _ = self.start(online=False)
            core, now = fake.core, [0]
            core.time.monotonic = lambda: now[0]
            sys.modules["phosphor.link"].time = core.time
            app.lock = lambda: setattr(app, "locked", pin)
            touched = [0]
            app.idle = lambda: now[0] - touched[0]

            def wait(seconds):
                for _ in range(int(seconds / 5)):
                    now[0] += 5
                    app.decide(False)
                    fake.flush()
            wait(620)
            self.assertTrue(app.auto.blank)
            app.auto.hold = True                     # 之前自己離開過串流或瀏覽器
            fake.hear("up", name="MAIN-PC")
            wait(20)
            self.assertTrue(app.auto.blank)
            touched[0] = now[0] + 5
            wait(5)
            self.assertFalse(app.auto.blank)
            self.assertEqual((bool(app.duo), app.trail[-1:] == ["鎖定"]), (not pin, pin))
            if pin:
                wait(620)
                self.assertTrue(app.auto.blank)

    def test_reconnect_idle(self):
        """還沒有玩過的畫面：主電腦後來才連上，也要開始顯示用量。"""
        fake, app, duo = self.start(online=False, pick="game")
        self.assertEqual(duo["face"], "idle")
        fake.hear("up", name="MAIN-PC")
        self.assertEqual(self.sent[-1], {"do": "watch", "to": 1})
        self.shows(fake, "顯示卡")

    def test_delete_then_leave(self):
        """按了刪除又換到音樂：4 秒後取消確認，不能弄壞音樂的畫面。"""
        fake, app, duo = self.start(card="days")
        next(w for w in fake.win.walk() if w.k.get("tooltip_text") == "刪除").emit("clicked")
        calm = [f for f in fake.gtk.timers.values() if f[0] == 4000][-1]
        fake.hear("media", title="歌", artist="人", album="", kind="music", playing=True, length=100, at=0, seek=True, previous=True, next=True, cover=None, tone="#5b8f7b")
        self.assertEqual(duo["face"], "music")
        beat = list(duo["beat"])
        calm[1](*calm[2])
        self.assertEqual((duo["beat"], duo["sure"]), (beat, None))

    def test_lock(self):
        """熄屏後要輸入 PIN 的話，解鎖後回到陪伴模式，解鎖前看不到內容。"""
        fake, app, _ = self.start()
        app.needs_pin = lambda: True
        app.mate_page()
        self.assertEqual((app.duo, app.mated, app.trail[-1:]), (None, True, ["鎖定"]))
        app.needs_pin = lambda: False
        app.locked = True
        app.unlocked()
        self.assertEqual(app.duo["face"], "clock")

    def test_pairing(self):
        fake = self.fake()
        fake.open("主電腦")
        fake.win.click("重新配對連接助手")
        self.assertTrue(fake.helper.on and fake.helper.pairing)
        fake.hear("code", code="012345", name="MAIN-PC")
        self.shows(fake, "012 345")
        fake.win.click("相同")
        self.assertEqual(fake.helper.sent[-1], {"answer": True})
        fake.hear("paired", name="MAIN-PC")
        self.shows(fake, "配對完成")
        fake.win.click("完成")
        self.assertFalse(fake.helper.on)                # 沒有開著陪伴模式就不用聽
        fake.hear("code", code="999999", name="別人")     # 沒有在配對時不能跳出來
        self.assertNotIn("999 999", fake.win.texts())
        fake.win.click("重新配對連接助手")
        fake.hear("pair-failed")
        fake.win.click("再試一次")
        self.assertTrue(fake.helper.pairing)
        fake.win.click("取消")
        self.assertIsNone(fake.helper.pairing)
        fake.win.click("重新配對連接助手")
        fake.app.home()                                 # 配對到一半按電源鍵離開
        self.assertEqual((fake.helper.on, fake.app.pairing_page), (False, None))
        fake.open("主電腦")
        fake.win.click("顯示歌詞")
        mate = sys.modules["phosphor.mate"]
        self.assertEqual(fake.core.read_line(mate.LYRICS_FILE), "on")
        fake.win.click("顯示歌詞")
        self.assertEqual(fake.core.read_line(mate.LYRICS_FILE), "off")


class Ui(unittest.TestCase):
    def test_motion(self):
        """動畫都要短，用到的名稱都有定義；鍵盤的按鍵不能有動畫，打字才不會慢。"""
        css = (UI / "style.css").read_text(encoding="utf-8")
        defined = set(re.findall(r"@keyframes (\w+)", css))
        rules = re.findall(r"^([^@\n{]+)\{[^}]*?animation: (\w+) (\d+)ms", css, re.M)
        self.assertEqual({name for _, name, _ in rules}, defined)
        self.assertLessEqual(max(int(ms) for _, _, ms in rules), 450)
        self.assertNotIn("infinite", css)    # 播完就停，閒置時不耗電
        for rule in re.findall(r"^\.key[^{]*\{[^}]*\}", css, re.M):
            self.assertNotRegex(rule, "animation|transition")

    def setUp(self):
        self.ui = load_ui()

    def test_wifi(self):
        text = "\n".join([
            " :24:5745 MHz:WPA2:Home", "*:78:2432 MHz:WPA2:Home", " :90:5180 MHz:WPA1 WPA2:A\\:B",
            " :50:5975 MHz:WPA3:Six", " :30:2412 MHz::Open", " :10:2412 MHz:WPA2:", "壞掉的行"])
        nets = self.ui.parse_wifi(text)
        self.assertEqual([n["ssid"] for n in nets], ["Home", "A:B", "Six", "Open"])
        self.assertEqual(nets[0]["band"], "2.4 GHz")
        self.assertTrue(nets[0]["active"])
        self.assertEqual([n["band"] for n in nets[1:3]], ["5 GHz", "6 GHz"])
        self.assertFalse(nets[3]["secure"])

    def test_host(self):
        for good in ("192.168.1.20", "MY-PC", "pc.local"):
            self.assertTrue(self.ui.valid_host(good), good)
        for bad in ("", "-x", "a b", "$(id)", "a;b", "a\n"):
            self.assertFalse(self.ui.valid_host(bad), bad)

    def test_quality_matches_session(self):
        """主畫面顯示的解析度和碼率要和 surface-session 實際用的一樣。"""
        script = (OVERLAY / "usr/local/bin/surface-session").read_text(encoding="utf-8")
        for key, _, note in self.ui.QUALITY:
            m = re.search(rf"^ +{key}\) +set -- (\d+)x(\d+) \d+ (\d+)000 --(no-)?yuv444", script, re.M)
            self.assertIsNotNone(m, key)
            self.assertIn(f"{m[1]} × {m[2]}", note)
            self.assertIn(f"{m[3]} Mbps", note)
            self.assertEqual("4:4:4" in note, m[4] is None, key)

    def test_saved_quality(self):
        with tempfile.TemporaryDirectory() as d:
            self.ui.QUALITY_FILE = os.path.join(d, "new", "quality")
            self.assertEqual(self.ui.read_quality(), "wifi")
            self.ui.write_line(self.ui.QUALITY_FILE, "full444")
            self.assertEqual(self.ui.read_quality(), "full444")
            self.ui.write_line(self.ui.QUALITY_FILE, "壞掉")
            self.assertEqual(self.ui.read_quality(), "wifi")

    def test_status_text(self):
        nets = self.ui.parse_wifi("*:82:5785 MHz:WPA2:Home")
        self.assertEqual(self.ui.wifi_text(nets), "Home　5 GHz　82%")
        self.assertEqual(self.ui.wifi_text([]), "未連線")
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(self.ui.read_battery(d))
            self.assertEqual(self.ui.battery_text(None), "關機、重新開機")
            self.ui.write_line(os.path.join(d, "BAT1", "capacity"), "86")
            self.ui.write_line(os.path.join(d, "BAT1", "status"), "Charging")
            self.assertEqual(self.ui.read_battery(d), (86, "Charging"))
            self.assertEqual(self.ui.battery_text((86, "Charging")), "電量 86%　充電中")
            self.assertEqual(self.ui.battery_text((15, "Discharging")), "電量 15%")

    def test_battery_alert(self):
        alert, off, on = self.ui.BatteryAlert(), "Discharging", "Charging"
        steps = [(50, off, None), (21, off, None), (20, off, 20), (19, off, None), (20, off, None), (10, off, 10), (9, off, None),
                 (4, off, 4), (3, off, None), (3, on, "hide"), (4, off, 4), (18, on, "hide"), (18, off, 18), (18, "Full", "hide")]
        for level, status, want in steps:   # 每一級只提醒一次，接上電源後重新計算
            self.assertEqual(alert.step((level, status)), want, (level, status))
        self.assertIsNone(alert.step(None))

    def test_brightness_percent(self):
        f = self.ui.brightness_percent
        self.assertEqual((f("1000 1000"), f("10 1000"), f("0 1000"), f("5000 1000")), (100, 0, 0, 100))
        self.assertTrue(30 < f("250 1000") < 70)
        for bad in ("", "500", "5 0", "a b"):
            self.assertIsNone(f(bad), bad)

    def test_parse_check(self):
        text = "[通過] 核心\n[問題] 沒有觸控裝置\n[通過] Wi-Fi 已連線\n       訊號 80%\n[資訊] 最高溫度 42 度\n雜訊"
        self.assertEqual(self.ui.parse_check(text), [["on", "核心", ""], ["bad", "沒有觸控裝置", ""],
                                                     ["on", "Wi-Fi 已連線", "訊號 80%"], ["", "最高溫度 42 度", "雜訊"]])
        self.assertEqual(self.ui.parse_check("壞了"), [])
        # surface-check 的每個標籤都要認得
        script = (OVERLAY / "usr/local/bin/surface-check").read_text(encoding="utf-8")
        for tag in re.findall(r"printf '(\[\S+\]) %s", script):
            self.assertEqual(len(self.ui.parse_check(tag + " x")), 1, tag)

    def test_keyboard(self):
        chars = set()
        for letters in (True, False):
            used = {}
            for what, col, row, width in self.ui.key_layout(letters):
                self.assertTrue(what in ("shift", "delete", "page", "space", "ok") or len(what) == 1, what)
                for c in range(col, col + width):
                    self.assertNotIn((c, row), used, what)   # 按鍵不能重疊
                    used[c, row] = what
                    self.assertTrue(0 <= c < 20 and 0 <= row < 5)
                if len(what) == 1:
                    chars |= {what, what.upper()} if letters else {what}
            self.assertTrue({"delete", "page", "space", "ok"} <= set(used.values()))
            for row in (0, 4):
                self.assertEqual(sum(r == row for _, r in used), 20)
        self.assertEqual(chars, {chr(c) for c in range(33, 127)})   # 密碼可能用到的字都打得出來

    def test_camera_order(self):
        rear, front = "\\_SB_.PCI0.I2C3.CAMR", "\\_SB_.PCI0.I2C2.CAMF"
        self.assertEqual(self.ui.camera_order([rear, front]), [front, rear])

    def test_host_online(self):
        with socket.create_server(("127.0.0.1", 0)) as srv:
            port = srv.getsockname()[1]
            self.assertTrue(self.ui.host_online("127.0.0.1", port))
        self.assertFalse(self.ui.host_online("127.0.0.1", port))


class Auto(unittest.TestCase):
    """用 5 秒一步的時間軸走過各種情況。"""
    @classmethod
    def setUpClass(cls):
        cls.ui = load_ui()

    def setUp(self):
        self.auto, self.now, self.idle = self.ui.Auto(), 0, 5

    def run_for(self, seconds, online, mode=None, enabled=True, touch=False, page=False):
        """回傳這段時間內的動作 [(第幾秒, 動作)]；遇到 connect 就停下。"""
        out, t = [], 0
        while t < seconds:
            t += 5; self.now += 5
            self.idle = 0 if touch else self.idle + 5
            a = self.auto.step(self.now, online, self.idle, mode, enabled, self.idle >= (60 if page else 5))
            if a:
                out.append((t, a))
            if a in ("connect", "try"):
                break
        return out

    def stream(self, seconds, retry):
        start = self.now
        self.assertEqual(self.run_for(seconds, True, "stream"), [])
        self.auto.ended(self.now, self.now - start, retry)

    def test_boot_connects(self):
        self.assertEqual(self.run_for(60, True), [(5, "connect")])

    def test_disabled(self):
        self.assertEqual(self.run_for(300, True, enabled=False), [])

    def test_offline_blank_then_host_starts(self):
        self.assertEqual(self.run_for(3600, False), [(605, "blank")])
        self.assertEqual(self.run_for(60, True), [(5, "connect")])
        self.assertFalse(self.auto.blank)

    def test_blank_connects_without_waiting(self):
        """熄屏時沒有人在操作，不用再等 60 秒。"""
        self.auto.BLANK_AFTER = 15
        self.assertEqual([a for _, a in self.run_for(30, False, page=True)], ["blank"])
        self.assertLess(self.idle, 60)
        self.assertEqual(self.run_for(10, True, page=True), [(5, "connect")])

    def test_touch_wakes_offline(self):
        self.run_for(700, False)
        self.assertEqual(self.run_for(5, False, touch=True), [(5, "wake")])
        self.assertEqual(self.run_for(900, False), [(600, "blank")])

    def test_long_stream_then_shutdown(self):
        """看了很久沒碰 Surface，關機後仍要先顯示面板 10 分鐘。"""
        self.run_for(5, True); self.stream(7200, retry=False)
        self.assertEqual([a for _, a in self.run_for(560, False)], [])
        self.assertEqual([a for _, a in self.run_for(120, False)], ["blank"])
        self.assertEqual([a for _, a in self.run_for(30, True)], ["connect"])

    def test_manual_exit_stays(self):
        self.run_for(5, True); self.stream(300, retry=False)
        self.assertEqual([a for _, a in self.run_for(3000, True)], ["blank"])
        self.assertEqual(self.run_for(5, True, touch=True), [(5, "wake")])
        self.assertEqual(self.run_for(5, True, touch=True), [(5, "connect")])

    def test_one_missed_check_is_not_offline(self):
        self.run_for(5, True); self.stream(300, retry=False)
        self.run_for(10, False)
        self.assertEqual(self.run_for(300, True), [])
        self.run_for(15, False)
        self.assertEqual(self.run_for(300, True), [(5, "connect")])

    def test_retry_limit(self):
        for _ in range(3):
            self.assertEqual([a for _, a in self.run_for(30, True)], ["connect"])
            self.stream(10, retry=True)
        self.assertEqual(self.run_for(295, True), [])       # 之後每 5 分鐘試一次
        self.assertEqual(self.run_for(30, True), [(5, "connect")])
        self.stream(10, retry=True)
        self.assertEqual(self.run_for(150, True), [])
        self.auto.started()                                 # 自己按「連線」就重新計算
        self.stream(10, retry=True)
        self.assertEqual([a for _, a in self.run_for(30, True)], ["connect"])

    def test_late_retry_stays_dark(self):
        """一直連不上時仍會熄屏；熄屏後繼續試，但不亮屏。連上再斷線就恢復正常的重試。"""
        seen = []
        for _ in range(8):
            got = self.run_for(400, True)
            seen += [a for _, a in got]
            while got[-1][1] not in ("connect", "try"):
                got = self.run_for(400, True)
                seen += [a for _, a in got]
            self.stream(45, retry=True)
        self.assertEqual(seen[:3], ["connect"] * 3)
        self.assertIn("blank", seen)
        self.assertEqual(set(seen[seen.index("blank") + 1:]), {"try"})
        self.auto.blank = False
        self.stream(600, retry=True)
        self.assertEqual(self.run_for(60, True), [(10, "connect")])

    def test_does_not_interrupt(self):
        self.assertEqual(self.run_for(300, True, touch=True), [])
        self.assertEqual(self.run_for(300, True, page=True)[0][1], "connect")
        self.assertGreaterEqual(self.idle, 60)

    def test_browser(self):
        """瀏覽器開著時不連線；沒有操作會熄屏、一碰就亮；關閉後留在主畫面。"""
        self.assertEqual(self.run_for(595, True, "browser"), [])
        self.assertEqual([a for _, a in self.run_for(60, True, "browser")], ["blank"])
        self.assertEqual([a for _, a in self.run_for(5, True, "browser", touch=True)], ["wake"])
        self.assertEqual(self.run_for(60, True, "browser", touch=True), [])
        self.auto.ended(self.now, 700, False)
        self.assertEqual(self.run_for(300, True), [])

    def test_moonlight_open(self):
        self.assertEqual(self.run_for(3000, True, "gui"), [])
        self.assertEqual([a for _, a in self.run_for(900, False, "gui")], ["blank"])

    def test_stream_state(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "log")
            self.assertEqual(self.ui.stream_state(p), "starting")
            for text, want in (("Starting video stream...", "starting"),
                               ("Received first video packet after 200 ms", "ok"),
                               ("Received first video packet after 200 ms\nConnection terminated: 0", "ok"),
                               ("Received first video packet after 200 ms\nConnection terminated: -100", "lost")):
                self.ui.write_line(p, text)
                self.assertEqual(self.ui.stream_state(p), want)


class Streams(unittest.TestCase):
    """串流成績、回報和自我檢查的判斷。"""
    STATS = ("1002\n00:16:42 - SDL Info (0): Global video stats\n----\nVideo stream: 2736x1824 57.42 FPS (Codec: HEVC)\n"
             "Frames dropped by your network connection: 0.10%\nFrames dropped due to network jitter: 4.88%\n"
             "Average network latency: 10 ms (variance: 10 ms)\nAverage decoding time: 0.97 ms\n")

    def setUp(self):
        self.ui = load_ui()
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for name in ("STREAMS_FILE", "SELFTEST_FILE"):
            setattr(self.ui, name, os.path.join(self.dir.name, name))

    def test_record(self):
        ui = self.ui
        r = ui.stream_record(self.STATS, "full444", False, 0)
        self.assertEqual((r["seconds"], r["network"], r["jitter"], r["latency"], r["decode"]), (1002, .1, 4.88, 10, .97))
        self.assertIn("「文字」", ui.stream_advice(r))
        self.assertIn("網路線", ui.stream_advice({**r, "quality": "wifi"}))
        self.assertEqual(ui.stream_advice({**r, "seconds": 30}), "")
        self.assertEqual(ui.stream_advice({**r, "jitter": 1}), "")
        self.assertEqual(ui.stream_advice(None), "")
        self.assertIsNone(ui.stream_record("3\n", "full", False))
        self.assertIsNone(ui.stream_record("", "full", False))
        na = ui.stream_record(self.STATS.replace("10 ms (variance: 10 ms)", "N/A"), "text", True, 0)
        self.assertIsNone(na["latency"])
        self.assertEqual(ui.stream_text(na)[1], time.strftime("%m-%d %H:%M", time.localtime(0)) + "　中途斷線　少顯示 5.0%")
        self.assertTrue(set(ui.EASIER) | set(ui.EASIER.values()) <= {q[0] for q in ui.QUALITY})

    def test_history(self):
        ui = self.ui
        r = ui.stream_record(self.STATS, "text", False, 0)
        for n in range(5):
            ui.save_stream({**r, "seconds": n}, keep=3)
        with open(ui.STREAMS_FILE, "a", encoding="utf-8") as f:
            f.write("壞掉的一行\n{}\n")
        self.assertEqual([x["seconds"] for x in ui.read_streams()], [2, 3, 4])

    def test_report(self):
        ui, home = self.ui, os.path.join(self.dir.name, "home")
        ui.run = lambda args, **k: (True, "GET https://10.0.0.2:47984/launch?rikey=SECRET&x=1 done" if args[0] == "journalctl" else "[通過] 核心")
        ok, text = ui.save_report(home, 0)
        self.assertTrue(ok, text)
        name, = os.listdir(os.path.join(home, "Downloads"))
        body = pathlib.Path(home, "Downloads", name).read_text(encoding="utf-8")
        self.assertIn("launch?… done", body)
        self.assertNotIn("SECRET", body)
        self.assertNotIn(":", name)     # Windows 不接受
        for part in ("== 系統檢查", "== 串流成績", "== 自我檢查\n還沒做過"):
            self.assertIn(part, body)

    def test_selfcheck(self):
        ui = self.ui
        self.assertIn("全黑", ui.frame_problem(bytes(40 * 30 * 4), 40, 30))
        self.assertIn("沒有內容", ui.frame_problem(b"\x80\x80\x80\xff" * 1200, 40, 30))
        self.assertEqual(ui.frame_problem((b"\x20\x20\x20\xff" * 20 + b"\xc0\xc0\xc0\xff" * 20) * 30, 40, 30), "")
        self.assertIn("不完整", ui.frame_problem(b"", 40, 30))
        self.assertEqual(ui.touch_problem([5, 28.4]), ("", "最多偏 28 像素"))
        self.assertEqual(ui.touch_problem([5, 90])[0], "位置不準")
        self.assertEqual(ui.touch_problem([5, None])[0], "1 個位置點不到")
        self.assertEqual(ui.touch_problem([None])[1], "")
        self.assertIsNone(ui.read_selftest())
        ui.write_line(ui.SELFTEST_FILE, json.dumps({"version": 126, "at": "x", "items": [[True, "觸控", ""]]}))
        self.assertEqual(ui.selftest_text(ui.read_selftest()), "版本 126　x\n[通過] 觸控")


class Brightness(unittest.TestCase):
    @unittest.skipUnless(shutil.which("bash"), "需要 bash")
    def test_off_and_on(self):
        with tempfile.TemporaryDirectory() as d:
            fake = pathlib.Path(d, "brightnessctl")
            fake.write_text('#!/bin/bash\necho "$*" >> calls\necho 1000\n', encoding="utf-8", newline="\n")
            fake.chmod(0o755)
            script = (OVERLAY / "usr/local/bin/surface-brightness").as_posix()
            subprocess.run(["bash", "-c", 'cd "$1"; export PATH="$PWD:$PATH" XDG_RUNTIME_DIR=. XDG_CONFIG_HOME=.\n'
                            'for a in on off off on on off up; do bash "$2" $a >/dev/null; done', "_", d, script], check=True)
            calls = pathlib.Path(d, "calls").read_text(encoding="utf-8").splitlines()
            off, on = "-q -c backlight -s set 0", "-q -c backlight -r"
            # 重複熄屏不能把 0 存成原本的亮度；熄屏時按音量鍵只會恢復
            self.assertEqual(calls, [off, on, off, on])

    @unittest.skipUnless(shutil.which("bash"), "需要 bash")
    def test_saved(self):
        """調整後存進設定，開機時套用；沒存過或內容壞掉就不動，太暗會拉回最低值。"""
        script = (OVERLAY / "usr/local/bin/surface-brightness").as_posix()
        def go(*actions, saved=None):
            with tempfile.TemporaryDirectory() as d:
                fake = pathlib.Path(d, "brightnessctl")
                fake.write_text('#!/bin/bash\ncase "${!#}" in max) echo 1000 ;; get) echo 420 ;; *) echo "$*" >> calls ;; esac\n',
                                encoding="utf-8", newline="\n")
                fake.chmod(0o755)
                keep = pathlib.Path(d, "surface-display", "brightness")
                if saved is not None:
                    keep.parent.mkdir()
                    keep.write_text(saved, encoding="utf-8", newline="\n")
                subprocess.run(["bash", "-c", 'cd "$1"; s=$2; shift 2; export PATH="$PWD:$PATH" XDG_RUNTIME_DIR=. XDG_CONFIG_HOME=.\n'
                                'for a in "$@"; do bash "$s" $a >/dev/null; done', "_", d, script, *actions], check=True)
                calls = pathlib.Path(d, "calls")
                return (calls.read_text(encoding="utf-8").splitlines() if calls.exists() else [],
                        keep.read_text(encoding="utf-8") if keep.exists() else None,
                        len(list(keep.parent.iterdir())) if keep.parent.exists() else 0)
        calls, saved, files = go("up")
        self.assertIn("set 5%+", calls[0])
        self.assertEqual((saved, files), ("420 1000\n", 1))
        self.assertEqual(go("restore", saved="420 1000\n")[0], ["-q -c backlight set 420"])
        self.assertEqual(go("restore", saved="0 1000\n")[0], ["-q -c backlight set 10"])
        self.assertEqual(go("restore", saved="99999 99999\n")[0], ["-q -c backlight set 1000"])
        for bad in (None, "", "abc 1", "-5 1000"):
            self.assertEqual(go("restore", saved=bad)[0], [], bad)
        self.assertEqual(go("off", saved="420 1000\n")[1], "420 1000\n")   # 熄屏不能蓋掉存好的亮度

    @unittest.skipUnless(shutil.which("bash"), "需要 bash")
    def test_range(self):
        with tempfile.TemporaryDirectory() as d:
            fake = pathlib.Path(d, "brightnessctl")
            fake.write_text("""#!/bin/bash
[ "${!#}" = max ] && { echo 100000; exit; }
echo "$*"
""", encoding="utf-8", newline="\n")
            fake.chmod(0o755)
            script = (OVERLAY / "usr/local/bin/surface-brightness").as_posix()
            for way, sign in (("up", 1), ("down", -1)):
                out = subprocess.run(["bash", "-c", 'cd "$1"; XDG_CONFIG_HOME=. PATH="$PWD:$PATH" bash "$2" "$3"', "_", d, script, way],
                                     capture_output=True, text=True, check=True).stdout
                m = re.search(r"-e(\d+) -n(\d+) set (\d+)%([+-])", out)
                exp, low, step = int(m[1]), int(m[2]), int(m[3])
                self.assertEqual(m[4], "+" if sign > 0 else "-")
                now, presses = (low, 0) if sign > 0 else (100000, 0)
                while now != (100000 if sign > 0 else low):
                    percent = (now / 100000) ** (1 / exp) * 100 + sign * step
                    now = min(max(round((percent / 100) ** exp * 100000), low), 100000)
                    presses += 1
                    self.assertLess(presses, 30)
                self.assertGreater(presses, 8)
                self.assertGreaterEqual(low, 1000)


class Session(unittest.TestCase):
    @unittest.skipUnless(shutil.which("bash"), "需要 bash")
    def test_moonlight_environment(self):
        """不管從哪裡打開，Moonlight 的介面都要放大，而且不出聲。"""
        script = (OVERLAY / "usr/local/bin/surface-session").as_posix()
        for action in ("open", "pair", "stream full444"):
            with self.subTest(action), tempfile.TemporaryDirectory() as d:
                d = pathlib.Path(d)
                (d / "surface-display").mkdir()
                (d / "surface-display/host").write_text("my-pc\n", encoding="utf-8", newline="\n")
                for name, text in (("moonlight", 'echo "$QT_SCALE_FACTOR $SDL_AUDIODRIVER $*"'), ("pgrep", "exit 1"), ("swaymsg", "exit 0")):
                    (d / name).write_text("#!/bin/sh\n" + text + "\n", encoding="utf-8", newline="\n")
                    (d / name).chmod(0o755)
                subprocess.run(["bash", "-c", 'cd "$1"; export PATH="$PWD:$PATH" XDG_CONFIG_HOME=. XDG_RUNTIME_DIR=. XDG_STATE_HOME=. '
                                'MOONLIGHT="$PWD/moonlight"; unset QT_SCALE_FACTOR; sh "$2" $3', "_", d.as_posix(), script, action], check=True)
                log = (d / "moonlight.log").read_text(encoding="utf-8")
                self.assertTrue(log.startswith("2 dummy "), log)
                if action.startswith("stream"):
                    self.assertIn("--resolution 2736x1824", log)


    @unittest.skipUnless(shutil.which("bash"), "需要 bash")
    def test_portrait(self):
        """螢幕直放時，串流解析度的長寬對調；同時留下統計。螢幕方向由 surface-rotate 決定，串流不會改它。"""
        script = (OVERLAY / "usr/local/bin/surface-session").as_posix()
        rotate = (OVERLAY / "usr/local/bin/surface-rotate").as_posix()
        for value, size, turn in (("90", "1824x2736", "90"), ("270", "1824x2736", "270"), ("off", "2736x1824", "normal"), ("auto", "2736x1824", "normal"),
                                  ("; reboot", "2736x1824", "normal")):
            with self.subTest(value), tempfile.TemporaryDirectory() as d:
                d = pathlib.Path(d)
                (d / "surface-display").mkdir()
                for name, text in (("host", "my-pc"), ("portrait", value)):
                    (d / "surface-display" / name).write_text(text + "\n", encoding="utf-8", newline="\n")
                for name, text in (("moonlight", 'echo "$*"; echo "Global video stats"; echo "x: 1"'), ("pgrep", "exit 1"), ("swaymsg", 'echo "$*" >> sway')):
                    (d / name).write_text("#!/bin/sh\n" + text + "\n", encoding="utf-8", newline="\n")
                    (d / name).chmod(0o755)
                subprocess.run(["bash", "-c", 'cd "$1"; export PATH="$PWD:$PATH" XDG_CONFIG_HOME=. XDG_RUNTIME_DIR=. XDG_STATE_HOME=. '
                                'MOONLIGHT="$PWD/moonlight"; sh "$3"; sh "$2" stream text', "_", d.as_posix(), script, rotate], check=True)
                self.assertIn(f"--resolution {size} --fps 30 --bitrate 40000 --yuv444", (d / "moonlight.log").read_text(encoding="utf-8"))
                self.assertEqual(re.findall(r"transform (\S+)", (d / "sway").read_text(encoding="utf-8")), [turn])
                stats = (d / "surface-last-stream").read_text(encoding="utf-8").splitlines()
                self.assertTrue(stats[0].isdigit() and stats[1:] == ["Global video stats", "x: 1"], stats)


class Grub(unittest.TestCase):
    def test_order(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            for v in ("6.12.117+deb13-amd64", "7.3.9-3-surface", "7.3.10-1-surface"):
                (d / f"vmlinuz-{v}").touch()
                (d / f"initrd.img-{v}").touch()
            (d / "vmlinuz-9.9-surface").touch()  # 沒有 initrd，不可列入
            (d / "uuid").write_text("1234-uuid\n")
            env = dict(os.environ, BOOT=d.as_posix(), UUID_FILE=(d / "uuid").as_posix())
            r = subprocess.run([BASH, (OVERLAY / "usr/local/sbin/surface-update-grub").as_posix()],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            cfg = (d / "grub/grub.cfg").read_text()
            order = [line.split("(")[1].split(")")[0] for line in cfg.splitlines()
                     if line.startswith("menuentry") and "Phosphor" in line]
            self.assertEqual(order, ["7.3.10-1-surface", "7.3.9-3-surface", "6.12.117+deb13-amd64"])
            self.assertIn("root=UUID=1234-uuid ro rootwait", cfg)
            self.assertIn("set fallback=", cfg)



def load_tool(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Settings(unittest.TestCase):
    def test_add(self):
        tool = load_tool("add-settings")
        slot = b"".join(b"%-511s\n" % (tool.SLOT + b"%06d" % i) for i in range(tool.SECTORS))
        with tempfile.TemporaryDirectory() as d:
            img, tar, out = (os.path.join(d, n) for n in ("a.img", "s.tar", "o.img"))
            pathlib.Path(img).write_bytes(b"x" * 5120 + slot + b"y" * 5120)
            (pathlib.Path(d) / "host").write_text("192.168.0.2\n")
            with tarfile.open(tar, "w") as t:
                t.add(os.path.join(d, "host"), "display/host")
            tool.main(img, tar, out)
            data = pathlib.Path(out).read_bytes()
            self.assertEqual((data[:5120], data[-5120:], len(data)), (b"x" * 5120, b"y" * 5120, 10240 + len(slot)))
            pathlib.Path(d, "slot.tar").write_bytes(data[5120:-5120])
            with tarfile.open(os.path.join(d, "slot.tar")) as t:
                self.assertEqual(t.getnames(), ["display/host"])
            with self.assertRaises(ValueError):  # 已經用掉的不能再放一次
                tool.main(out, tar)

    @unittest.skipUnless(shutil.which("mke2fs"), "需要 mke2fs")
    def test_backup(self):
        tool = load_tool("backup-settings")
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d, "root")
            want = {"etc/NetworkManager/system-connections/家裡 5G.nmconnection": b"[wifi]\n",
                    "home/display/.config/surface-display/host": b"192.168.0.2\n",
                    "home/display/.config/Moonlight Game Streaming Project/Moonlight.conf": b"k" * 9000}
            for name, data in want.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(data)
            fs, img, tar = (os.path.join(d, n) for n in ("fs", "disk.img", "s.tar"))
            subprocess.run(["mke2fs", "-q", "-t", "ext4", "-L", "surface-root", "-O", "^metadata_csum_seed,^orphan_file",
                            "-d", root, fs, "32M"], check=True)
            gpt = bytearray(1 << 20)
            gpt[512:520] = b"EFI PART"
            struct.pack_into("<QII", gpt, 512 + 72, 2, 128, 128)
            gpt[1024:1040] = tool.ROOT_TYPE.bytes_le
            struct.pack_into("<Q", gpt, 1024 + 32, 2048)
            pathlib.Path(img).write_bytes(bytes(gpt) + pathlib.Path(fs).read_bytes())
            tool.main(img, tar)
            with tarfile.open(tar) as t:
                got = {m.name: t.extractfile(m).read() for m in t}
            self.assertEqual(got, {"wifi/家裡 5G.nmconnection": b"[wifi]\n", "display/host": b"192.168.0.2\n",
                                   "moonlight/Moonlight.conf": b"k" * 9000})



class Share(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui, cls.share = load_ui(), load_ui("surface-camera-share")

    def ask(self, onvif, name, inner="", kind="media"):
        body = f'<{name} xmlns="http://www.onvif.org/ver10/{kind}/wsdl">{inner}</{name}>'
        got = onvif.answer(name, ET.fromstring(body), "192.168.0.7", kind == "media")
        return got and ET.fromstring(self.share.envelope(got))

    def test_onvif(self):
        """Windows 加入攝影機時的指令；設定要留到下次開機。"""
        m = self.share
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "surface-display", "camera-onvif")
            onvif = m.Onvif(m.State(path))
            for name in ("GetServiceCapabilities", "GetSystemDateAndTime", "GetDeviceInformation", "GetHostname",
                         "GetNetworkProtocols", "GetCapabilities", "GetServices", "GetScopes"):
                self.assertIsNotNone(self.ask(onvif, name, kind="device"), name)
            for name in ("GetServiceCapabilities", "GetVideoSources", "GetProfiles", "GetVideoSourceConfigurations",
                         "GetVideoEncoderConfigurations", "GetVideoEncoderConfigurationOptions", "GetVideoEncoderConfiguration"):
                self.assertIsNotNone(self.ask(onvif, name), name)
            self.assertEqual(m.text(self.ask(onvif, "GetStreamUri"), "Uri"), "rtsp://192.168.0.7:8554/camera")
            self.assertIsNone(self.ask(onvif, "SystemReboot", kind="device"))
            size = "<Configuration><Encoding>H264</Encoding><Width>{}</Width><Height>{}</Height><BitrateLimit>99999</BitrateLimit></Configuration>"
            self.assertIsNone(self.ask(onvif, "SetVideoEncoderConfiguration", size.format(640, 480)))
            self.assertIsNotNone(self.ask(onvif, "SetVideoEncoderConfiguration", size.format(1280, 720)))
            self.assertIsNotNone(self.ask(onvif, "CreateProfile", "<Name>a&amp;b</Name><Token>t1</Token>"))
            self.assertIsNotNone(self.ask(onvif, "AddVideoEncoderConfiguration", "<ProfileToken>t1</ProfileToken>"))
            again = m.State(path)
            self.assertEqual(again.data, onvif.state.data)
            self.assertEqual((again.data["size"], again.data["kbps"]), ([1280, 720], 12000))
            self.assertIn("a&b", [e.text for e in self.ask(m.Onvif(again), "GetProfiles").iter()])

    def test_discovery(self):
        """Windows 11 實際送出的搜尋內容。"""
        probe = ('<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope" '
                 'xmlns:wsa="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:wsd="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
                 'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><soap:Header><wsa:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</wsa:To>'
                 '<wsa:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</wsa:Action><wsa:MessageID>urn:uuid:1</wsa:MessageID>'
                 '</soap:Header><soap:Body><wsd:Probe><wsd:Types>dn:NetworkVideoTransmitter</wsd:Types></wsd:Probe></soap:Body></soap:Envelope>')
        with tempfile.TemporaryDirectory() as d:
            state = self.share.State(os.path.join(d, "camera-onvif"))
            got = ET.fromstring(self.share.discovery_reply(state, probe.encode(), "192.168.0.7", 1, 1))
            self.assertEqual(self.share.text(got, "RelatesTo"), "urn:uuid:1")
            self.assertEqual(self.share.text(got, "XAddrs"), "http://192.168.0.7:8555/onvif/device_service")
            printer = probe.replace("NetworkVideoTransmitter", "PrintDeviceType").encode()
            self.assertIsNone(self.share.discovery_reply(state, printer, "192.168.0.7", 2, 1))

    def test_rtsp(self):
        """從連線到收到影像走一遍：拆開封包後，內容要和編碼器送出的完全一樣。"""
        m = self.share
        frames = [[b"\x67\x4d\x40\x28\xff", b"\x68\xee\x3c\x80", b"\x65" + bytes([i % 255 + 1]) * n]
                  for i, n in enumerate((1, 1398, 1399, 1400, 1401, 2796, 2797, 90000))]
        with tempfile.TemporaryDirectory() as d:
            child, data = os.path.join(d, "child.py"), os.path.join(d, "data")
            with open(data, "wb") as f:
                for i, units in enumerate(frames):
                    m.write_frame(f, b"".join(b"\0\0\0\1" + n for n in units), i * 3000)
            with open(child, "w", encoding="utf-8") as f:
                f.write(f"import sys, time\nsys.stdout.buffer.write(open({data!r}, 'rb').read())\nsys.stdout.flush()\ntime.sleep(30)\n")
            m.COMMAND, m.ui.CAMERA_LIVE = [sys.executable, child, "x"], os.path.join(d, "live")
            m.State.parameter_sets = lambda self: (frames[0][0], frames[0][1])
            server = m.Threaded(("127.0.0.1", 0), m.Rtsp)
            server.state = m.State(os.path.join(d, "camera-onvif"))
            server.guard = type("G", (), {"ok": False, "allows": lambda self, a: self.ok})()
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with socket.create_connection(server.server_address, 5) as s:   # 不是主電腦：直接關閉
                    self.assertEqual(s.recv(10), b"")
                server.guard.ok = True
                with socket.create_connection(server.server_address, 5) as s, s.makefile("rwb") as f:
                    def call(method, extra=""):
                        f.write(f"{method} rtsp://x/camera RTSP/1.0\r\nCSeq: 1\r\n{extra}\r\n".encode())
                        f.flush()
                        head = b""
                        while not head.endswith(b"\r\n\r\n"):
                            head += f.readline()
                        size = next((int(x.split(b":")[1]) for x in head.split(b"\r\n") if x.startswith(b"Content-Length")), 0)
                        self.assertIn(b"200 OK", head)
                        return f.read(size)
                    self.assertIn(b"profile-level-id=4D4028", call("DESCRIBE"))
                    self.assertFalse(os.path.exists(m.ui.CAMERA_LIVE))   # 還沒播放，不能打開鏡頭
                    call("SETUP", "Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n")
                    call("PLAY")
                    got, units, part, seq = [], [], b"", None
                    while len(got) < len(frames):
                        mark, channel, size = struct.unpack(">BBH", f.read(4))
                        p = f.read(size)
                        self.assertEqual(mark, 0x24)
                        if channel:
                            continue
                        number = struct.unpack_from(">H", p, 2)[0]
                        self.assertIn(seq, (None, (number - 1) & 0xFFFF))
                        seq, body = number, p[12:]
                        self.assertLessEqual(len(body), 1400)
                        if body[0] & 31 == 28:
                            part = (bytes([body[0] & 0xE0 | body[1] & 31]) if body[1] & 0x80 else part) + body[2:]
                            if body[1] & 0x40:
                                units.append(part)
                        else:
                            units.append(body)
                        if p[1] & 0x80:
                            got.append(units)
                            units = []
                    self.assertEqual(got, frames)
                    self.assertTrue(os.path.exists(m.ui.CAMERA_LIVE))
                for _ in range(100):   # 對方離開後要停止拍攝
                    if not os.path.exists(m.ui.CAMERA_LIVE):
                        break
                    time.sleep(.05)
                self.assertFalse(os.path.exists(m.ui.CAMERA_LIVE))
            finally:
                server.shutdown()
                server.server_close()

    def test_names(self):
        """用本機連線測查詢和回答，不送到區域網路。"""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0))

            def serve():
                for _ in range(2):
                    data, peer = s.recvfrom(9000)
                    s.sendto(self.share.mdns_reply(data, self.share.NAME, "192.168.0.7") or b"junk", peer)
            threading.Thread(target=serve, daemon=True).start()
            self.assertEqual(self.ui.mdns_lookup("Surface-Display.local", 2, s.getsockname()), ["192.168.0.7"])
            self.assertEqual(self.ui.mdns_lookup("other.local", .5, s.getsockname()), [])

    def test_find(self):
        """假的 Apollo 在本機廣播自己。名稱和網路上的一致才記名稱，否則記位址。"""
        name = lambda n: b"".join(bytes([len(p)]) + p for p in n.encode().split(b".")) + b"\0"
        rec = lambda owner, kind, data: name(owner) + struct.pack(">HHIH", kind, 1, 60, len(data)) + data
        body = {"text": ""}

        class Info(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body["text"].encode())

            def log_message(self, *a):
                pass
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Info)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))

        def serve():
            while True:
                try:
                    q, peer = s.recvfrom(9000)
                    kind = struct.unpack_from(">H", q, self.ui.dns_name(q, 12)[1])[0]
                    one = "studio." + self.ui.NVSTREAM
                    s.sendto(b"junk", peer)
                    s.sendto(q[:2] + struct.pack(">5H", 0x8400, 0, 1, 0, 2) + rec(self.ui.NVSTREAM, kind, name(one)) +
                             rec(one, 33, struct.pack(">3H", 0, 0, 47989) + name("studio.local")) +
                             rec("studio.local", 1, bytes([127, 0, 0, 1])), peer)
                except OSError:
                    return
        threading.Thread(target=serve, daemon=True).start()
        find = lambda: self.ui.find_hosts(.6, s.getsockname(), web.server_port)
        try:
            for shown, save in (("Studio", "Studio"), ("書房電腦", "127.0.0.1")):
                body["text"] = f"<root><hostname>{shown}</hostname><uniqueid>A1</uniqueid></root>"
                self.assertEqual(find(), [{"name": shown, "address": "127.0.0.1", "save": save}])
            body["text"] = "<html>路由器</html>"
            self.assertEqual(find(), [])
        finally:
            web.shutdown()
            web.server_close()
            s.close()

    def test_log_tail(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "log")
            self.assertEqual(self.ui.log_tail(path, 3), "")
            with open(path, "w", encoding="utf-8") as f:
                f.write("一\n二\n三\n" + "x" * 500 + "\n")
            self.assertEqual(self.ui.log_tail(path, 2), "三\n" + "x" * 150)

    def test_choice(self):
        with tempfile.TemporaryDirectory() as d:
            self.ui.CAMERA_FILE = os.path.join(d, "camera")
            self.assertEqual(self.ui.read_camera(), ("CAMF", 0))
            self.ui.write_line(self.ui.CAMERA_FILE, "CAMR 2")
            self.assertEqual(self.ui.read_camera(), ("CAMR", 2))


if __name__ == "__main__":
    unittest.main(verbosity=2)
