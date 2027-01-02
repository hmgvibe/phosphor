"""用假的 GTK 和範例資料，執行真正的主畫面程式。SCENES 是每一頁怎麼打開；測試和 tools/preview-ui.py 共用。"""
import json
import math
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
SHARE = HERE.parent / "overlay/usr/local/share/surface"
GB = 1 << 30
WIFI = "\n".join(["*:82:5180 MHz:WPA2:Home-5G", " :74:2437 MHz:WPA2:Home", " :58:5745 MHz:WPA2:Studio", " :41:2412 MHz::Cafe Free Wi-Fi",
                  " :33:5240 MHz:WPA2 WPA3:Neighbour", " :21:2462 MHz:WPA2:Printer-Setup"])
CHECK = """[通過] 核心 7.3.11-1-surface
[通過] 硬體解碼 HEVC
[通過] 硬體解碼 HEVC 4:4:4
[通過] 觸控服務執行中
[通過] 找到觸控裝置
[通過] 找到筆
[通過] Wi-Fi 已連線
       訊號 82%，5180 MHz，866 Mbit/s
[資訊] 主電腦沒有回應 ping
       Windows 可能擋掉，不代表不能串流
[通過] 可以調整螢幕亮度
[通過] 找到喇叭
[通過] 系統已安裝在內建硬碟
[通過] 個人資料已加密
[通過] 系統占用 2067 MB
[通過] 記憶體使用 552 MB
[資訊] 最高溫度 44 度
[資訊] 開機時間 11.8 秒"""


def part(name, label, start, size, *mounts):
    return {"name": name, "size": size, "start": start // 512, "partlabel": label, "mountpoints": list(mounts)}


DISK = json.dumps({"blockdevices": [{"name": "nvme0n1", "size": 119 * GB, "start": None, "partlabel": None, "mountpoints": [], "children": [
    part("nvme0n1p1", "phosphor-esp", 1 << 20, GB // 2, "/boot/efi"), part("nvme0n1p2", "phosphor-a", (1 << 20) + GB // 2, 16 * GB, "/"),
    part("nvme0n1p3", "phosphor-b", (1 << 20) + GB // 2 + 16 * GB, 16 * GB), part("nvme0n1p4", "phosphor-data", (1 << 20) + GB // 2 + 32 * GB, 86 * GB + GB // 2 - (2 << 20), "/srv/surface")]}]})


class Helper:
    """假的連接助手連線：記下送出去的要求。"""
    fingerprint, pairing, paired = "a" * 64, None, True

    def __init__(self):
        self.sent, self.on = [], False

    def start(self):
        self.on = True

    def stop(self):
        self.on = False

    def known(self):
        return {"name": "MAIN-PC", "token": "x"} if self.paired else {}

    def send(self, do, **more):
        self.sent.append({"do": do, **more})
        return True

    def pair_begin(self):
        self.pairing = {"until": 1e9, "busy": False, "answer": None}

    def pair_answer(self, same):
        self.sent.append({"answer": same})

    def pair_cancel(self):
        self.pairing = None


class Fake:
    """一台裝好而且設定完的 Surface。files 是程式會讀的檔案內容，answers 是指令的輸出，可以在打開頁面之前改。"""

    def __init__(self, tmp, tall=False):
        import fakegtk
        fakegtk.install()
        fakegtk.timers.clear()
        for name in [n for n in sys.modules if n.split(".")[0] == "phosphor"]:
            del sys.modules[name]
        if str(SHARE) not in sys.path:
            sys.path.insert(0, str(SHARE))
        from phosphor import companion, core, faces, home, widgets
        from phosphor.app import App
        self.gtk, self.core, self.tmp = fakegtk, core, tmp
        for name, value in list(vars(core).items()):     # 會寫入的檔案都改到暫存資料夾
            if name.endswith("_FILE") or name in ("BROWSER_STATUS", "BROWSER_LAST", "DISK_PASSWORD", "UPDATE_SEEN", "CAMERA_LIVE"):
                setattr(core, name, os.path.join(tmp, name))
        core.CONF = tmp                  # 陪伴模式的存檔
        companion.mate.LYRICS_FILE = os.path.join(tmp, "lyrics")
        at = time.strftime("%Y-%m-%d %H:%M", time.localtime(1798790400))
        self.files = {
            core.HOST_FILE: "MAIN-PC.local", core.QUALITY_FILE: "full444", core.INSTALLED: "1", "/etc/phosphor-version": "134", core.VAULT_MARK: "1",
            core.VAULT_OPEN: "1", core.CAMERA_FIRMWARE: "1", core.DISK_PASSWORD: "abcd-efgh-jkmn",
            core.DISK_STATUS: json.dumps({"state": "on", "free": 79 * GB, "total": 84 * GB}),
            core.BROWSER_LAST: json.dumps({"minutes": 20, "hot": 44, "busy": 4, "video": True})}
        pathlib.Path(core.STREAMS_FILE).write_text("\n".join(json.dumps(
            {"at": at, "quality": q, "seconds": s, "network": n, "jitter": j, "latency": ms}) for q, s, n, j, ms in
            (("full444", 5400, .1, .2, 7), ("full", 1260, 0, .1, 6), ("text", 2940, .3, .2, 9), ("full444", 840, 1.2, .8, 14))))
        self.battery = (76, "Discharging")
        self.hosts = [{"name": "MAIN-PC", "save": "MAIN-PC.local", "address": "192.168.0.20"}, {"name": "LAPTOP", "save": "LAPTOP.local", "address": "192.168.0.31"}]
        self.versions = {core.BROWSER_APP: "1.101.68", core.FIREFOX_APP: ""}
        self.answers = {"nmcli": (True, WIFI), "surface-check": (True, CHECK), "lsblk": (True, DISK),
                        "/usr/local/sbin/surface-disk": (True, json.dumps({"data": True, "space": 0})),
                        "/usr/local/sbin/surface-install": (True, "model=KIOXIA KBG40ZNS128G\ngb=128\ncontent=Windows 或其他資料\nid=1")}
        self.vault = {"info": {"ok": True, "tpm": True, "room": True, "files": 42, "size": 3 * GB}, "key": {"ok": True, "key": "k7mp2xqa9tdwh4rn6ybc3vfe"}}
        self.places = [("資料碟", "/srv/surface/files"), ("這台 Surface 的下載", "/home/display/Downloads")]
        now = time.mktime((2027, 1, 1, 20, 30, 0, 0, 0, -1))
        self.listing = [("專案資料", True, 0, now), ("旅行照片", True, 0, now - 90000)] + [(n, False, s, now - i * 50000) for i, (n, s) in enumerate((
            ("會議紀錄.pdf", 824000), ("桌面設計稿 最終版 修改三 給客戶確認.png", 4200000), ("示範影片.mp4", 268000000), ("待辦.txt", 1200), ("報價單 2027.xlsx", 48000),
            ("封面.webp", 310000), ("備份.zip", 1900000000)))]
        self.ran, self.queue = [], []
        read, exists = core.read_line, os.path.exists
        core.read_line = lambda p: "" if p in self.files and not self.files[p] else read(p) if exists(p) else str(self.files.get(p, ""))
        core.os = type(sys)("os")
        core.os.__dict__.update(vars(os))
        core.os.path = type(sys)("path")
        core.os.path.__dict__.update(vars(os.path))
        core.os.path.exists = lambda p: bool(self.files[p]) if p in self.files else exists(p)
        for m in [m for n, m in sys.modules.items() if n.startswith("phosphor.") and m is not core and hasattr(m, "os")]:
            m.os = core.os
        core.run = self.run
        core.find_hosts = lambda *a: self.hosts
        core.own_address = lambda h: "192.168.0.52"
        core.vault_ask = lambda what, **k: self.vault.get(what, {"ok": True})
        core.read_battery = lambda *a: self.battery
        core.host_online = lambda *a: True
        core.browser_version = lambda app=core.BROWSER_APP: self.versions[app]
        core.space = lambda p: (5 * GB, 79 * GB)
        core.disk_map.__defaults__ = (lambda p: (2 * GB, 13 * GB) if p == "/" else (5 * GB, 79 * GB),)
        core.files.places = lambda *a: self.places
        core.files.listing = lambda *a: self.listing
        core.files.free_text = lambda p: "剩 79 GB" if "srv" in p else "剩 12 GB" if "home" in p else "剩 54 GB"
        core.time = type(sys)("time")
        core.time.__dict__.update(vars(time))

        def plain(w, text, px, line=1, thin=False):
            w.set_label(text)
            w.k.update(px=px, line=line, thin=thin)

        def ink(w, text, px, *more):
            plain(w, text, px, *more)
            w.k["margin_start"] = max(0, widgets.EDGE - round(px * .05))
        home.set_ink_text = faces.set_ink_text = ink
        companion.set_text = faces.set_text = plain
        companion.picture = faces.picture = lambda data: None
        self.clock = 50000.0          # 陪伴模式用的時鐘不會自己走，兩次畫出來才會一樣
        companion.time = faces.time = type(sys)("time")
        companion.time.__dict__.update(vars(time), monotonic=lambda: self.clock, time=lambda: 1798861680.0)
        faces.subprocess = type(sys)("subprocess")
        faces.subprocess.Popen = lambda args: self.ran.append(args) or type("P", (), {"terminate": lambda s: None, "wait": lambda s: 0})()
        fake = self

        class Screen(App):
            def background(self, work, done):
                fake.queue.append((work, done))

            def float_on(self, name, content, *_, **k):
                self.floats[name] = content

            def float_off(self, name):
                self.floats.pop(name, None)
        self.app = Screen()
        self.app.motion, self.app.tall = False, tall
        self.win = self.app.win = sys.modules["gi.repository"].Gtk.ApplicationWindow()
        self.win.top = True
        self.helper = self.app.peer = Helper()
        self.app.auto.since, self.app.auto.online, self.app.wifi_now = 0, True, "Home-5G　5 GHz　82%"

    def run(self, args, **k):
        self.ran.append(args)
        return self.answers.get(args[0], (True, ""))

    def flush(self, rounds=6):
        """執行排著的背景工作，包括它們再排進來的。"""
        for _ in range(rounds):
            todo, self.queue[:] = self.queue[:], []
            for work, done in todo:
                done(work())

    def open(self, name):
        for step in SCENES[name]:
            step(self)
            self.flush()
        return self.win.get_child()


    def hear(self, t, /, **body):
        self.app.mate_heard(t, {"t": t, **body})


def page(name, *a):
    return lambda f: getattr(f.app, name)(*a)


def click(text):
    return lambda f: f.win.click(text)


def put(**files):
    """改檔案內容，名稱用 core 裡的常數。"""
    return lambda f: f.files.update({getattr(f.core, k): v for k, v in files.items()})


def have(**what):
    return lambda f: f.__dict__.update(what)


def unset(f):
    f.files.update({f.core.HOST_FILE: "", f.core.VAULT_MARK: "", f.core.VAULT_OPEN: ""})


def usb(f):
    f.files[f.core.INSTALLED] = ""


def pick(*names):
    """在資料夾頁選取檔案。"""
    def go(f):
        for n in names:
            w = next(w for w in f.win.walk() if w.get_label() == n)
            while not (w.parent and any("pick" in s.css for s in w.parent.kids)):
                w = w.parent
            next(s for s in w.parent.kids if "pick" in s.css).set_active(True)
    return go


def frames(w, h):
    """鏡頭頁：假裝收到影像。"""
    def go(f):
        cam = f.app.camera
        cam["picture"].sample = (w, h)
        cam["note"].set_label(f"實際 {w} × {h}　每秒 30 張　預覽像照鏡子，傳出去的方向是正常的")
    return go


def without_data(disk):
    """還沒建立資料碟時的分割區。"""
    d = json.loads(disk)
    d["blockdevices"][0]["children"].pop()
    return json.dumps(d)


def shake(m, half):
    """範例遊戲每半秒最久的一張畫面，平常約 7 毫秒。每 19 分鐘有一段比較卡。"""
    rnd = lambda n: (math.sin(n * 127.1 + 31.7) * 43758.5453) % 1
    jolts = [(6 + rnd(m * 7 + i) * 48, rnd(m * 13 + i)) for i in range((1 + int(rnd(m + .5) * 3) if rnd(m) > .45 else 0) + (3 if m % 19 > 14 else 0))]
    return 7.5 + rnd(m * 61 + half) * 3 + sum(110 * size * max(0, 1 - abs(half / 2 - at) / .7) for at, size in jolts)


STATS = {"cpu": 54, "clock": 4.2, "ram": [14, 32], "gpu": 97, "heat": 86, "vram": [7.2, 8]}


def companion(activity="idle", card="todo", tool="note", played=100, online=True, **more):
    """打開陪伴模式，並送來範例資料。"""
    def go(f):
        import datetime
        app, now = f.app, f.clock
        app.mate_page()
        mate, today = app.mate, datetime.date.today()
        mate.book.todos = [["回覆郵件", False], ["整理資料夾", False], ["備份檔案", True], ["繳交作業", False]]
        mate.book.days = [("旅行", today + datetime.timedelta(13)), ("農曆新年", today + datetime.timedelta(35)), ("朋友生日", today + datetime.timedelta(77))]
        mate.book.note = "轉接頭放在背包前袋\n週一問報告格式"
        mate.book.games["game"] = "主線：先去燈塔找守衛\n倉庫密碼 4 7 1 9\n配裝：冰抗護甲＋長弓"
        app.duo.update(card=card, tool=tool, **more)
        if online:
            f.hear("up", name="MAIN-PC")
            f.hear("audio", volume=60, muted=False)
            f.hear("apps", list=[{"id": str(i), "name": n, "icon": None} for i, n in enumerate(("瀏覽器", "檔案總管", "音樂", "遊戲平台", "終端機", "專案資料夾", "截圖"))])
        if activity in ("game", "over"):
            start = now - played * 60 - 38
            f.clock = start
            f.hear("game", name="範例遊戲", id="game", played=0, fps="ok")
            for s in range(played * 60 + 38):
                f.clock = start + s + .5
                m, at = divmod(s, 60)
                gaps = [shake(m, at * 2), shake(m, at * 2 + 1)]
                warm = round(76 + 8 * math.sin(m / 7.5) + 4 * math.sin(m / 3.1))
                mate.hear("stats", {**STATS, "heat": warm, "fps": round(min(144, 1000 / (6.9 + sum(gaps) / 40))), "gaps": gaps}, f.clock)
            f.clock = now
            if activity == "over":
                f.hear("game", name=None)
            else:
                mate.hear("stats", {**STATS, "fps": 131, "gaps": [9, 8]}, now)
        if activity in ("music", "video"):
            f.hear("media", title="歌曲名稱" if activity == "music" else "範例影片標題，比較長的時候會自動換行", artist="演出者" if activity == "music" else "影片網站", album="",
                   kind=activity, playing=True, length=242 if activity == "music" else 1450, at=99 if activity == "music" else 512, seek=True, previous=True, next=True, cover=None,
                   tone="#e3a23c" if activity == "music" else "#1f5261")
        app.mate_build()
    return go


LYRICS = [(0, "♪"), (12, "窗外的燈一盞一盞亮了"), (20, "把今天的事放在桌角"), (28, "你說晚風會繞遠路回來"), (36, "我就把門留著"), (46, "慢慢走　不用趕"), (54, "街燈會陪你轉彎"), (62, "慢慢說　我都在"),
          (70, "等水燒開"), (80, "♪"), (88, "舊唱片轉到第三首歌"), (96, "影子也跟著打拍子"), (104, "沒寫完的信摺成小船"), (112, "放進今晚的雨"), (122, "慢慢走　不用趕")]


def sing(f):
    """已經查到歌詞（示範用，自己寫的）。"""
    f.app.mate.words, f.app.mate.words_for = LYRICS, ("歌曲名稱", "演出者", 242)
    f.app.mate_show()


STICK = [("資料碟", "/srv/surface/files"), ("這台 Surface 的下載", "/home/display/Downloads"), ("隨身碟 PHOTOS", "/run/media/surface/PHOTOS")]
folder = page("folder_page", "資料碟", "/srv/surface/files", "/srv/surface/files")
SCENES = {
    "主畫面": [page("home")],
    "主畫面：第一次使用": [unset, page("home")],
    "主畫面：有更新": [lambda f: f.files.update({f.core.UPDATE_STATE + "ready": "135"}), page("home")],
    "主畫面：文字畫質": [put(QUALITY_FILE="text"), page("home")],
    "主畫面：陪伴": [put(MODE_FILE="companion"), page("home")],
    "主畫面：陪伴，還沒配對": [put(MODE_FILE="companion"), lambda f: setattr(f.helper, "paired", False), page("home")],
    "電源": [page("home"), page("power_popup")],
    "菜單": [page("home"), page("settings_page")],
    "菜單：還沒加密": [unset, page("home"), page("settings_page")],
    "菜單：隨身碟": [usb, page("home"), page("settings_page")],
    "Wi-Fi": [page("wifi_page")],
    "Wi-Fi：沒有網路": [have(answers={"nmcli": (True, "")}), lambda f: setattr(f.app, "wifi_now", f.core.WIFI_OFF), page("wifi_page")],
    "Wi-Fi 密碼": [page("input_page", "Studio 的密碼", "連線失敗，請檢查密碼。", "surface2027", lambda *_: None, lambda t: len(t) >= 8, None, "連線", True)],
    "主電腦": [page("host_page")],
    "主電腦：手動輸入": [page("host_input")],
    "瀏覽器": [page("browser_page")],
    "瀏覽器：還沒安裝": [have(versions={}), lambda f: f.versions.update({f.core.BROWSER_APP: "", f.core.FIREFOX_APP: "153.9.0"}), page("browser_page")],
    "瀏覽器：安裝中": [lambda f: f.versions.update({f.core.BROWSER_APP: ""}), put(BROWSER_STATUS='{"state": "downloading", "progress": 0.46, "text": ""}'),
                 lambda f: setattr(f.app, "adding", "install"), page("browser_page")],
    "檔案": [have(places=STICK), page("files_page")],
    "資料夾": [folder],
    "資料夾：選了一個": [folder, pick("會議紀錄.pdf")],
    "資料夾：選了幾個": [folder, pick("專案資料", "會議紀錄.pdf", "待辦.txt")],
    "資料夾：貼上": [lambda f: setattr(f.app, "clip", (["/a", "/b"], False)), folder],
    "新資料夾": [page("name_page", "新資料夾", "", lambda _: None, lambda: None)],
    "硬碟": [page("disk_page")],
    "硬碟：還沒建立": [lambda f: f.answers.update({"/usr/local/sbin/surface-disk": (True, json.dumps({"data": False, "space": 86 * GB})), "lsblk": (True, without_data(DISK))}), page("disk_page")],
    "鏡頭": [page("camera_page"), frames(1920, 1080)],
    "系統檢查": [page("check_page")],
    "系統檢查：可以更新": [put(UPDATE_STATUS='{"state": "ready", "version": 135, "progress": 1}'), page("check_page"), lambda f: f.gtk.tick()],
    "系統檢查：隨身碟": [usb, page("check_page")],
    "自我檢查": [page("finish_selfcheck", [(True, "前鏡頭", "1920 × 1080"), (False, "後鏡頭", "沒有畫面")], [12, 9, 15, 11, 6])],
    "安裝": [usb, page("install_page")],
    "安裝：最後確認": [usb, page("install_confirm", {"model": "KIOXIA KBG40ZNS128G", "gb": "128", "content": "Windows 或其他資料", "id": "1"})],
    "安裝：進行中": [put(INSTALL_STATUS="46|正在複製系統和設定"), lambda f: setattr(f, "flush", lambda: None), page("install", {"id": "1"}), lambda f: f.gtk.tick()],
    "加密": [unset, page("vault_page")],
    "復原金鑰": [page("vault_key", "482913", False, None)],
    "輸入新的 PIN": [page("choose_pin", "設定 PIN", lambda *_: None, lambda: None)],
    "輸入復原金鑰": [page("recover_page")],
    "鎖定": [page("lock_page")],
    "陪伴：時鐘": [companion()],
    "陪伴：時鐘，計時中": [companion(card="timer"), lambda f: f.app.mate.timer.toggle(f.clock - 400), page("mate_update")],
    "陪伴：時鐘，正計時": [companion(card="timer"), click("正計時"), lambda f: f.app.mate.watch.toggle(f.clock - 754), page("mate_update")],
    "陪伴：時鐘，自訂時長": [companion(card="timer"), click("自訂")],
    "陪伴：時鐘，倒數日": [companion(card="days")],
    "陪伴：新增倒數日": [companion(card="days"), click("新增倒數日")],
    "陪伴：時鐘，便箋": [companion(card="note")],
    "陪伴：主電腦沒開": [companion(online=False)],
    "陪伴：遊戲": [companion("game")],
    "陪伴：遊戲，剛開始": [companion("game", played=2)],
    "陪伴：遊戲，控制": [companion("game", tool="control")],
    "陪伴：遊戲，時間": [companion("game", tool="time"), click("30 分")],
    "陪伴：賽後報告": [companion("over")],
    "陪伴：沒有玩過": [companion(pick="game"), lambda f: f.hear("stats", **STATS)],
    "陪伴：音樂": [companion("music"), sing],
    "陪伴：音樂，放大歌詞": [companion("music", big=True), sing],
    "陪伴：音樂，沒開歌詞": [companion("music")],
    "陪伴：影片": [companion("video")],
    "陪伴：沒有在播放": [companion(pick="media")],
    "陪伴：啟動台": [companion(), page("mate_open")],
    "陪伴：啟動台，Surface": [companion(), page("mate_open"), click("Surface")],
    "配對助手": [page("host_page"), page("mate_pair")],
    "配對助手：比對": [page("host_page"), page("mate_pair"), lambda f: f.hear("code", code="483921", name="MAIN-PC")],
    "配對助手：完成": [page("host_page"), page("mate_pair"), lambda f: f.hear("paired", name="MAIN-PC")],
}
