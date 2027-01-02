"""主畫面的判斷和讀寫：設定檔、網路、更新、硬碟、自動連線。不碰畫面，所以能單獨載入和測試。"""
import ctypes
import glob
import http.client
import importlib.util
import json
import os
import pathlib
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location(
    "surface_files", os.path.join(os.path.dirname(os.path.abspath(__file__)), "../files.py"))
files = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(files)

CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "surface-display")
HOST_FILE = os.path.join(CONF, "host")
QUALITY_FILE = os.path.join(CONF, "quality")
MODE_FILE = os.path.join(CONF, "mode")  # 「連線」進入哪一個：companion 是陪伴模式，其他是延伸螢幕
AUTO_FILE = os.path.join(CONF, "auto")  # 內容是 off 時不自動連線
MOTION_FILE = os.path.join(CONF, "motion")  # 內容是 off 時不播放介面動畫
CAMERA_FILE = os.path.join(CONF, "camera")  # 傳到主電腦要用的鏡頭和色彩，例如 CAMF 0
BRIGHTNESS_FILE = os.path.join(CONF, "brightness")  # surface-brightness 存的「亮度 最大值」
PORTRAIT_FILE = os.path.join(CONF, "portrait")  # 螢幕方向：90 或 270 是直放，auto 跟著感應器，沒有或 off 是橫放
STREAMS_FILE = os.path.join(CONF, "streams")  # 每次串流的成績，一行一次
SHARE_FILE = os.path.join(CONF, "camera-share")  # 內容是 on 時可以傳到主電腦
RUN_DIR = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
IDLE_FILE = os.path.join(RUN_DIR, "surface-idle")        # swayidle：5 秒沒有操作
TURN_FILE = os.path.join(RUN_DIR, "surface-turn")        # surface-rotate：螢幕現在的方向
CLI_FILE = os.path.join(RUN_DIR, "surface-cli-stream")   # surface-session：主畫面開的串流正在跑
STATS_FILE = os.path.join(RUN_DIR, "surface-last-stream")   # surface-session：剛結束的串流
MANUAL_FILE = os.path.join(RUN_DIR, "surface-manual")    # surface-session：使用者自己離開
LOCK_FILE = os.path.join(CONF, "lock")  # 內容是 off 時，熄屏後不用輸入 PIN
LOCKED_FILE = os.path.join(RUN_DIR, "surface-locked")   # 存在：熄屏後鎖著，要輸入 PIN
VAULT_MARK, VAULT_OPEN, VAULT_STATUS, VAULT_SOCKET = (   # 由 surface-vault 建立：已加密、已解鎖、加密進度、溝通的管道
    "/etc/phosphor-vault", "/run/surface-vault/open", "/run/surface-vault/status", "/run/surface-vault.sock")
KEY_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"   # 復原金鑰用的字，和 surface-vault 一致
SELFTEST_FILE = os.path.join(CONF, "selftest")  # 上次自我檢查：版本、時間、結果
LOG_FILE = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")), "moonlight.log")

# 代號、名稱、說明。實際參數在 surface-session，tests/test_static.py 會核對兩邊一致。
QUALITY = [
    ("wifi", "省頻寬", "1824 × 1216　15 Mbps"),
    ("full", "全解析度", "2736 × 1824　40 Mbps"),
    ("text", "文字", "2736 × 1824　4:4:4　30 幀　40 Mbps"),
    ("full444", "最清晰", "2736 × 1824　4:4:4　80 Mbps"),
]


def quality_note(key, tall):
    """畫質的說明。直放時長寬對調，和實際串流的解析度一樣。"""
    size, _, rest = next(note for k, _, note in QUALITY if k == key).partition("　")
    return (" × ".join(reversed(size.split(" × "))) if tall else size) + "　" + rest


LIBCAMERA_LOG = os.path.expanduser("~/.local/state/libcamera.log")  # 留到下次開機，可從隨身碟讀出來查問題
CAMERA_LOG = "/run/surface-camera.log"
CAMERA_LIVE = os.path.join(RUN_DIR, "surface-camera-live")  # 存在：正在傳到主電腦
# 前面的不能用就自動換下一個。1280x720 以下會換成感光元件的低解析度模式，實測 640x480 會爆閃，所以不提供
CAMERA_SIZES = [(1920, 1080), (1296, 972)]
CAMERA_CODES = ("CAMF", "CAMR")   # 前鏡頭、後鏡頭在名稱裡的代號
CAMERA_COLORS = [("標準", 1.0), ("鮮豔", 1.3), ("更鮮豔", 1.6)]  # 色彩校正之後再乘上的飽和度


def vault_state():
    """off 沒有加密、locked 等著輸入 PIN、open 已解鎖。"""
    return "off" if not os.path.exists(VAULT_MARK) else "open" if os.path.exists(VAULT_OPEN) else "locked"


def vault_ask(what, **more):
    """請 surface-vault 做一件事，回傳它的答覆。加密要幾分鐘，所以不設時限。"""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(VAULT_SOCKET)
            s.sendall(json.dumps({"do": what, **more}).encode() + b"\n")
            got = b""
            while not got.endswith(b"\n") and (part := s.recv(4096)):
                got += part
        answer = json.loads(got)
        return answer if isinstance(answer, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {"ok": False, "text": "加密服務沒有回應，請重新開機再試。"}


def vault_progress(text):
    try:
        got = json.loads(text)
        return min(1, max(0, float(got["part"]))), str(got["text"])
    except (ValueError, KeyError, TypeError):
        return 0, ""


def weak_pin(pin):
    """太好猜的 PIN 回傳說明，可以用就回傳空字串。"""
    steps = {int(b) - int(a) for a, b in zip(pin, pin[1:])}
    if len(steps) == 1 and steps <= {0, 1, -1} or len(set(pin)) == 1:
        return "太好猜了，不要用重複或連續的數字。"
    return ""


def direction():
    """使用者選的螢幕方向：off、90、270、auto。"""
    got = read_line(PORTRAIT_FILE)
    return got if got in ("90", "270", "auto") else "off"


def tilt_sensor(base="/sys/bus/iio/devices"):
    """方向感應器的資料夾，找不到是 None。"""
    for path in sorted(glob.glob(os.path.join(base, "iio?device*"))):
        if read_line(os.path.join(path, "name")) == "accel_3d":
            return path
    return None


def tilt_way(x, y, z):
    """重力的方向 → 螢幕要轉幾度。平放或角度不明顯時是 None，維持原狀。"""
    if abs(x) > 1.7 * abs(y) and abs(x) > .5 * abs(z):
        return "270" if x > 0 else "90"
    if -y > 1.7 * abs(x) and -y > .3 * abs(z):
        return "normal"
    return None


def read_tilt(base="/sys/bus/iio/devices"):
    path = tilt_sensor(base)
    try:
        return tilt_way(*(int(read_line(os.path.join(path, f"in_accel_{a}_raw"))) for a in "xyz")) if path else None
    except ValueError:
        return None


def camera_order(names):
    """前鏡頭排第一。名稱是韌體裡的路徑，前鏡頭是 CAMF，後鏡頭是 CAMR；紅外線鏡頭沒有驅動能用，不列出來。"""
    return sorted([n for n in names if "CAMF" in n or "CAMR" in n] or names, key=lambda n: ("CAMF" not in n, n))


def camera_names(Gst):
    monitor = Gst.DeviceMonitor()
    monitor.add_filter("Source/Video", None)
    monitor.start()
    names = [d.get_display_name() for d in monitor.get_devices()]
    monitor.stop()
    return camera_order(names)


def read_camera():
    """回傳 (鏡頭代號, 色彩編號)。"""
    m = re.fullmatch(r"(CAM[FR]) (\d)", read_line(CAMERA_FILE))
    return (m[1], int(m[2]) % len(CAMERA_COLORS)) if m else ("CAMF", 0)


def log_tail(path, lines):
    """檔案最後幾行，太長的行截短；讀不到就是空字串。"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "\n".join(x[:150] for x in f.read().splitlines()[-lines:])
    except OSError:
        return ""


def camera_text():
    if os.path.exists(CAMERA_LIVE):
        return "正在傳到主電腦"
    return "可傳到主電腦" if read_line(SHARE_FILE) == "on" else "預覽畫質"


class Settle:
    """鏡頭剛啟動時，自動曝光會來回調整，畫面忽明忽暗。亮度穩定後才讓畫面出現；一直不穩定時，從第一張起最多等 limit 秒。"""
    FRAMES, SPREAD, DARK = 10, .03, 16    # 連續幾張、亮度相差多少以內才算穩定；太暗時曝光多半還在調高

    def __init__(self, limit=2.5):
        self.limit, self.began, self.recent, self.done = limit, None, [], False

    def ready(self, data, now):
        """data：這一張的亮度資料。只抽樣，不必看完整張。"""
        if not self.done:
            self.began = self.began or now
            part = data[1::3988]    # 4 的倍數，所以在 RGBA 裡每次都取到綠色
            self.recent = (self.recent + [sum(part) / max(len(part), 1)])[-self.FRAMES:]
            low, high = min(self.recent), max(self.recent)
            self.done = now - self.began >= self.limit or (
                len(self.recent) == self.FRAMES and low >= self.DARK and high - low <= high * self.SPREAD + 1)
        return self.done


def camera_pipeline(Gst, source, size, on_frame):
    """影像來源 → RGBA → on_frame(寬, 高, 資料)。on_frame 在 GStreamer 的執行緒裡執行。"""
    pipeline = Gst.parse_launch(
        "capsfilter name=size ! queue max-size-buffers=2 leaky=downstream ! videoconvert ! "
        "video/x-raw,format=RGBA ! appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false")
    pipeline.get_by_name("size").set_property(
        "caps", Gst.Caps.from_string(f"video/x-raw,width={size[0]},height={size[1]}"))
    pipeline.add(source)
    source.link(pipeline.get_by_name("size"))

    def sample(sink):
        s = sink.emit("pull-sample")
        if s:
            info, buf = s.get_caps().get_structure(0), s.get_buffer()
            on_frame(info.get_value("width"), info.get_value("height"), buf.extract_dup(0, buf.get_size()))
        return Gst.FlowReturn.OK
    pipeline.get_by_name("sink").connect("new-sample", sample)
    return pipeline


def draw_frame(Graphene, snapshot, texture, width, height, mirror, turn=0):
    """把影像置中畫進 width x height，太大就等比縮小。mirror：左右相反，像照鏡子，只影響預覽。
    turn：螢幕順時針轉了幾度。鏡頭跟著機身一起轉，所以影像要轉回來。"""
    w, h = texture.get_width(), texture.get_height()
    a, b = (h, w) if turn else (w, h)
    k = min(1, width / a, height / b)
    snapshot.save()
    snapshot.translate(Graphene.Point().init(width / 2, height / 2))
    if turn:
        snapshot.rotate(-turn)
    if mirror:
        snapshot.scale(-1, 1)
    snapshot.append_texture(texture, Graphene.Rect().init(-w * k / 2, -h * k / 2, w * k, h * k))
    snapshot.restore()


def parse_wifi(text):
    """解析 nmcli -t -f IN-USE,SIGNAL,FREQ,SECURITY,SSID 的輸出，同名網路只留訊號最強的。"""
    best = {}
    for line in text.splitlines():
        parts = line.split(":", 4)
        if len(parts) != 5 or not parts[4]:
            continue
        ssid = re.sub(r"\\(.)", r"\1", parts[4])
        freq = int(re.sub(r"\D", "", parts[2]) or 0)
        item = {
            "ssid": ssid,
            "active": parts[0] == "*",
            "signal": int(parts[1] or 0),
            "band": "6 GHz" if freq >= 5925 else "5 GHz" if freq >= 4900 else "2.4 GHz",
            "secure": parts[3] not in ("", "--"),
        }
        old = best.get(ssid)
        if old is None or (item["active"], item["signal"]) > (old["active"], old["signal"]):
            best[ssid] = item
    return sorted(best.values(), key=lambda i: (not i["active"], -i["signal"]))


def valid_host(text):
    return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", text) is not None


def read_line(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.readline().strip()
    except OSError:
        return ""


def write_line(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text + "\n")


def read_quality():
    saved = read_line(QUALITY_FILE)
    return saved if saved in [q[0] for q in QUALITY] else QUALITY[0][0]


def companion():
    """主畫面選的是不是陪伴模式。"""
    return read_line(MODE_FILE) == "companion"


INSTALLED = "/etc/phosphor-installed"   # 有這個檔案：系統已經在內建硬碟上
INSTALL_STATUS = "/run/surface-install/status"
UPDATE_STATUS = "/run/surface-update/status"
UPDATE_FILE = os.path.join(CONF, "update")   # 內容是 off 就不自動更新
CAMERA_FIRMWARE = "/usr/lib/firmware/intel/ipu/ipu4p_fw.bin"


UPDATE_STATE = "/var/lib/surface/update-"     # 後面接 ready、done、failed，內容是版本
UPDATE_TRIAL = "/run/surface-update/trial"    # 剛更新、還在確認中的版本
UPDATE_SEEN = os.path.join(CONF, "update-seen")   # 使用者按過「知道了」的訊息


def update_notice(ready, done, failed, seen, trial=""):
    """主畫面上方的更新提示，回傳 (種類, 文字)；沒有要說的就是空的。"""
    if trial:
        return "trial", f"已更新到版本 {trial}，正在確認運作正常…"
    if ready:
        return "ready", f"版本 {ready} 已準備好"
    if failed and seen != "failed " + failed:
        return "failed", f"版本 {failed} 無法啟動，已回到原本的版本"
    if done and not failed and seen != "done " + done:
        return "done", f"已更新到版本 {done}"
    return "", ""


def update_text(line, failed="", ready=""):
    """更新狀態檔的一行 JSON，回傳 (狀態, 給使用者看的文字)。"""
    try:
        got = json.loads(line)
        state, version = got["state"], got["version"]
        done = f"（{got['progress']:.0%}）"
    except (ValueError, KeyError, TypeError):
        if ready:   # 重新開機後狀態檔會消失，但準備好的更新還在
            return "ready", f"版本 {ready} 已準備好，按「重新開機並更新」套用。"
        return "", f"版本 {failed} 無法正常啟動，已自動回到這一版。" if failed else ""
    return state, {
        "checking": "正在檢查更新…",
        "current": "已經是最新版。",
        "downloading": f"正在下載版本 {version}{done}",
        "preparing": f"正在準備版本 {version}{done}",
        "ready": f"版本 {version} 已準備好，按「重新開機並更新」套用。",
        "error": got.get("text") or "更新時發生錯誤。",
    }.get(state, "")


def install_target(text):
    """surface-install info 的輸出，欄位不齊就回傳 None。"""
    got = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    return got if all(got.get(k) for k in ("model", "gb", "content", "id")) else None


def install_progress(line):
    """狀態檔的一行「進度|說明」，回傳 (0 到 1 的進度或 None, 說明)。"""
    done, _, text = line.partition("|")
    return (min(100, int(done)) / 100 if done.isdigit() else None), text


DISK_STATUS = "/run/surface-disk/status"        # surface-disk：資料碟正在分享時才有
DISK_ERROR = "/run/surface-disk-error"          # 建立資料碟失敗的原因
DISK_PASSWORD = os.path.join(CONF, "disk-password")
DISK_NAME = "surface-display.local"


def disk_state(line):
    """資料碟狀態檔的一行 JSON，回傳 (狀態, 主畫面的簡短說明, 完整說明)。空間用和 Windows 一樣的算法。"""
    try:
        got = json.loads(line)
        if got["state"] == "on":
            free, total = got["free"] / (1 << 30), got["total"] / (1 << 30)
            return "on", f"剩 {free:.0f} GB", f"剩 {free:.0f} GB，共 {total:.0f} GB"
        return "error", "有問題", got.get("text") or "資料碟無法使用。"
    except (ValueError, KeyError, TypeError):
        return "", "給主電腦存檔", ""


LSBLK = ["lsblk", "-Jb", "-o", "NAME,SIZE,START,PARTLABEL,MOUNTPOINTS"]


def space(path):
    """回傳 (已用, 剩餘)；讀不到時是 None。"""
    try:
        s = os.statvfs(path)
        return (s.f_blocks - s.f_bfree) * s.f_frsize, s.f_bavail * s.f_frsize
    except OSError:
        return None


def disk_map(text, usage=space):
    """把 lsblk 的 JSON 變成系統所在硬碟的空間分佈：(總共, [(種類, 名稱, 大小, 說明, 已用比例)])，照硬碟上的順序排。"""
    size_text = files.size_text
    try:
        for disk in json.loads(text)["blockdevices"]:
            parts = sorted(disk.get("children") or [], key=lambda p: int(p["start"]))
            if not any("/" in (p.get("mountpoints") or []) for p in parts):
                continue
            total, at, out = int(disk["size"]), 0, []

            def gap(end):
                if end - at > 64 << 20:      # 對齊用的小空隙不列
                    out.append(("free", "未使用", end - at, size_text(end - at), 0))
            for p in parts:
                start, size = int(p["start"]) * 512, int(p["size"])      # start 的單位固定是 512 位元組
                gap(start)
                at = start + size
                name, mounts = p.get("partlabel") or "", p.get("mountpoints") or []
                inside = p.get("children") or []      # 加密的分割區，掛載點在裡面那一層
                mounts = mounts + [m for c in inside for m in c.get("mountpoints") or []]
                kind, title, note, used = "other", name or p["name"], size_text(size), 0
                if name == "phosphor-esp":
                    kind, title = "boot", "開機"
                elif "/" in mounts:
                    kind, title, got = "system", "系統", usage("/")
                    if got:
                        used, note = got[0] / max(1, sum(got)), f"已用 {size_text(got[0])}，共 {size_text(size)}"
                elif name in ("phosphor-a", "phosphor-b"):
                    kind, title, note = "spare", "備用系統", f"{size_text(size)}，更新時使用"
                elif name == "phosphor-data":
                    kind, title = "data", "資料碟（已加密）" if inside else "資料碟"
                    got = usage("/srv/surface") if "/srv/surface" in mounts else None
                    if got:
                        used, note = got[0] / max(1, sum(got)), f"已用 {size_text(got[0])}，剩 {size_text(got[1])}"
                out.append((kind, title, size, note, used))
            gap(total)
            return total, out
    except (ValueError, KeyError, TypeError):
        pass
    return 0, []


def bar_widths(sizes, width, least=16):
    """照比例分配寬度。太小的至少有 least，多出來的從其他較寬的扣。"""
    total, small = sum(sizes), set()
    while True:
        room, rest = width - least * len(small), total - sum(sizes[i] for i in small)
        new = {i for i, n in enumerate(sizes) if i not in small and n * room < least * rest}
        if not new:
            return [least if i in small else int(n * room / rest) for i, n in enumerate(sizes)]
        small |= new


BROWSER_APP = os.path.expanduser("~/.local/share/phosphor/brave")
FIREFOX_APP = os.path.expanduser("~/.local/share/phosphor/firefox")  # 改用 Brave 以前裝的，還可以打開
BROWSER_STATUS = os.path.join(RUN_DIR, "surface-browser-status")   # surface-browser：安裝進度或錯誤
BROWSER_LAST = os.path.join(RUN_DIR, "surface-browser-last")       # surface-browser：上次使用的溫度和解碼方式
COOL_FILE = os.path.join(CONF, "browser-cool")                     # 內容是 off 時，開著瀏覽器也不限制處理器
VOLUME_FILE = os.path.join(RUN_DIR, "surface-volume")              # surface-volume：剛調過的音量


def browser_version(app=BROWSER_APP):
    """已安裝的版本；沒有安裝就是空字串。"""
    version = read_line(os.path.join(app, "phosphor-version"))
    if version:
        return version
    try:
        with open(os.path.join(app, "application.ini"), encoding="utf-8", errors="replace") as f:
            m = re.search(r"^Version=([\d.]+)", f.read(), re.M)
    except OSError:
        return ""
    return m[1] if m else "?"


def browser_state(version, line):
    """回傳 (狀態, 菜單的簡短說明, 完整說明, 進度)。狀態：on、busy、error、空白（沒有安裝）。"""
    try:
        got = json.loads(line)
        state, part, text = got["state"], float(got["progress"]), str(got["text"])
    except (ValueError, KeyError, TypeError):
        state, part, text = "", 0, ""
    if state == "downloading":
        return "busy", f"正在下載 {part:.0%}", "正在下載 Brave…", part * .9
    if state == "unpacking":
        return "busy", "正在安裝", "正在安裝 Brave…", .92
    if version:
        return "on", f"Brave {version}", "", 1
    return ("error", "沒有裝成功", text, 0) if state == "error" else ("", "還沒有安裝", "", 0)


def browser_last(line):
    """上次使用瀏覽器的成績：[(項目, 內容)]；不到一分鐘或沒有資料就是空的。"""
    try:
        got = json.loads(line)
        if got["minutes"] < 1:
            return []
        return [("時間", f"{got['minutes']} 分鐘"), ("最高溫度", f"{got['hot']} 度"), ("處理器平均", f"{got['busy']}%"),
                ("影片解碼", "由顯示晶片處理" if got["video"] else "沒有用到硬體解碼")]
    except (ValueError, KeyError, TypeError):
        return []


USB_ERROR = "/run/surface-usb-error"      # surface-usb：讀不到或退不出隨身碟的原因


def disk_busy(line):
    """主電腦還開著資料碟裡的檔案時，回傳 (檔案數, 說明)；沒有就是 (0, "")。"""
    try:
        got = json.loads(line)
        count, names = int(got["count"]), got["files"]
        return (count, f"主電腦還在使用「{names[0]}」" + (f"等 {count} 個檔案" if count > 1 else "")) if count else (0, "")
    except (ValueError, KeyError, TypeError, IndexError):
        return 0, ""


def own_address(host):
    """主電腦要用哪個位址連到這台 Surface。不會真的送出資料。"""
    for address in host_addresses(host)[:1] if host else []:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((address, 9))
                return s.getsockname()[0]
        except OSError:
            pass
    return ""


MDNS = ("224.0.0.251", 5353)
NVSTREAM = "_nvstream._tcp.local"   # Apollo 廣播自己時用的服務名稱


def dns_name(data, at):
    """讀 DNS 封包裡的名稱，回傳 (小寫名稱, 下一個位置)。"""
    parts, after = [], None
    for _ in range(64):
        n = data[at]
        if n >= 0xC0:   # 指到前面出現過的名稱
            after = after or at + 2
            at = (n & 0x3F) << 8 | data[at + 1]
        elif n:
            parts.append(data[at + 1:at + 1 + n].decode("utf-8", "replace").lower())
            at += 1 + n
        else:
            return ".".join(parts), after or at + 1
    raise ValueError("名稱格式錯誤")


def mdns_question(name, kind=1):
    labels = b"".join(bytes([len(p)]) + p for p in name.encode().split(b"."))
    return struct.pack(">6H", 0, 0, 1, 0, 0, 0) + labels + b"\0" + struct.pack(">HH", kind, 0x8001)


def mdns_answers(data, name):
    """回應裡屬於 name 的 IPv4 位址。"""
    return [socket.inet_ntoa(data[at:at + 4]) for owner, kind, at, size in mdns_records(data)
            if kind == 1 and size == 4 and owner == name.lower()]


def mdns_records(data):
    """封包裡的每一筆記錄：(名稱, 種類, 內容位置, 內容長度)。"""
    questions, *counts = struct.unpack_from(">4H", data, 4)
    at, found = 12, []
    for _ in range(questions):
        at = dns_name(data, at)[1] + 4
    for _ in range(sum(counts)):
        owner, at = dns_name(data, at)
        kind, _, _, size = struct.unpack_from(">HHIH", data, at)
        found.append((owner, kind, at + 10, size))
        at += 10 + size
    return found


def mdns_lookup(name, timeout=1.0, address=MDNS):
    """在區域網路廣播查詢名稱。Windows 電腦會回答自己的「電腦名稱.local」。"""
    found, end = [], time.monotonic() + timeout
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        try:
            s.sendto(mdns_question(name), address)
            while (left := end - time.monotonic()) > 0:
                s.settimeout(left)
                try:
                    new = mdns_answers(s.recv(9000), name)
                    if new and not found:   # 有多張網路卡時會分開回答，再等一下收齊
                        end = min(end, time.monotonic() + 0.3)
                    found += new
                except (ValueError, IndexError, struct.error):
                    pass   # 看不懂的封包就略過
        except OSError:
            pass
    return list(dict.fromkeys(found))


def find_hosts(timeout=2.5, address=MDNS, port=47989):
    """搜尋區域網路裡正在執行 Apollo（或 Sunshine）的電腦。沒有網路時回傳 None。
    結果是 [{"name": 顯示名稱, "address": 位址, "save": 要記住的名稱或位址}]。"""
    machines, start = {}, time.monotonic()   # 來源位址 -> (電腦名稱, 位址清單)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        sent = 0
        while (now := time.monotonic() - start) < timeout:
            if sent <= now:   # Wi-Fi 廣播可能會漏，所以每秒問一次
                try:
                    s.sendto(mdns_question(NVSTREAM, 12), address)
                except OSError:
                    return None
                sent += 1
            s.settimeout(max(.01, min(sent, timeout) - now))
            try:
                data, peer = s.recvfrom(9000)
                records = mdns_records(data)
                if not any(owner == NVSTREAM and kind == 12 for owner, kind, _, _ in records):
                    continue
                target = next((dns_name(data, at + 6)[0] for owner, kind, at, _ in records
                               if kind == 33 and owner.endswith("." + NVSTREAM)), "")
                machines[peer[0]] = (target, [peer[0]] + mdns_answers(data, target))
            except (OSError, ValueError, IndexError, struct.error):
                pass   # 逾時，或看不懂的封包
    found = {}

    def check(target, addresses):
        for a in dict.fromkeys(addresses[:4]):
            info = host_info(a, port)
            if info:
                name, key = info
                # Moonlight 用名稱找電腦。名稱和網路上的一致才記名稱，位址改變時仍找得到
                same = valid_host(name) and target == name.lower() + ".local"
                found.setdefault(key, {"name": name, "address": a, "save": name if same else a})
                return
    jobs = [threading.Thread(target=check, args=m, daemon=True) for m in list(machines.values())[:16]]
    for j in jobs:
        j.start()
    for j in jobs:
        j.join(8)
    return sorted(found.values(), key=lambda h: h["name"].lower())


def host_info(address, port=47989):
    """詢問 Apollo 的 (名稱, 識別碼)；不是 Apollo 就回傳 None。"""
    c = http.client.HTTPConnection(address, port, timeout=1.5)
    try:
        c.request("GET", "/serverinfo")
        text = c.getresponse().read(65536).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return None
    finally:
        c.close()
    name, key = (re.search(rf"<{t}>([^<]+)</{t}>", text) for t in ("hostname", "uniqueid"))
    if not name or not key:
        return None
    return "".join(ch for ch in name[1] if ch.isprintable())[:40] or address, key[1]


def host_addresses(host):
    """主電腦的 IPv4 位址。家用路由器常常不認得電腦名稱，所以查不到時改用區域網路廣播。"""
    try:
        return list(dict.fromkeys(a[4][0] for a in socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)))
    except OSError:
        name = host if host.lower().endswith(".local") else host + ".local"
        return mdns_lookup(name) if name.count(".") == 1 else []


last_address = {}   # 上次連得到的位址，先試它就不用每次都查詢


def host_online(host, port=47989):
    """Apollo 的服務有沒有回應。不用 ping，因為 Windows 會擋。"""
    def reachable(address):
        try:
            socket.create_connection((address, port), timeout=1.5).close()
            last_address[host] = address
            return True
        except OSError:
            return False
    known = last_address.pop(host, None)
    if known and reachable(known):
        return True
    return any(reachable(a) for a in host_addresses(host)[:4] if a != known)


def stream_state(path=None):
    """從 Moonlight 的紀錄判斷：starting 還沒有畫面、ok 有畫面、lost 斷線。

    斷線時 Moonlight 會停在錯誤視窗等人按，不會自己結束，所以要看紀錄。
    """
    try:
        with open(path or LOG_FILE, encoding="utf-8", errors="replace") as f:
            log = f.read()
    except OSError:
        return "starting"
    if re.search(r"Connection terminated: -?[1-9]", log):
        return "lost"
    return "ok" if "Received first video packet" in log else "starting"


# 畫質不夠順時建議改用哪一檔
EASIER = {"full444": "text", "text": "wifi", "full": "wifi"}


def stream_record(text, quality, lost, when=None):
    """surface-session 留下的秒數和統計 → 一筆成績。沒有統計（還沒有畫面就結束）是 None。"""
    seconds, _, log = text.partition("\n")
    part = log.rpartition("Global video stats")[2] if "Global video stats" in log else ""

    def value(name):
        m = re.search(re.escape(name) + r": ([0-9.]+)", part)
        return float(m[1]) if m else None
    network, jitter = value("Frames dropped by your network connection"), value("Frames dropped due to network jitter")
    if network is None or jitter is None or not seconds.strip().isdigit():
        return None
    return {"at": time.strftime("%Y-%m-%d %H:%M", time.localtime(when)), "quality": quality, "seconds": int(seconds), "lost": bool(lost),
            "network": network, "jitter": jitter, "latency": value("Average network latency"), "decode": value("Average decoding time")}


def read_streams(path=None):
    out = []
    try:
        with open(path or STREAMS_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    out.append({**r, "seconds": int(r["seconds"]), "network": float(r["network"]), "jitter": float(r["jitter"])})
                except (ValueError, KeyError, TypeError):
                    pass
    except OSError:
        pass
    return out


def save_stream(record, path=None, keep=200):
    lines = [json.dumps(r, ensure_ascii=False) for r in (read_streams(path) + [record])[-keep:]]
    write_line(path or STREAMS_FILE, "\n".join(lines))


def quality_name(key):
    return next((name for k, name, _ in QUALITY if k == key), key)


def stream_text(r):
    """一筆成績 → (標題, 說明)。"""
    minutes = r["seconds"] // 60
    length = f"{minutes // 60} 小時 {minutes % 60} 分" if minutes >= 60 else f"{minutes} 分鐘" if minutes else f"{r['seconds']} 秒"
    note = [f"少顯示 {r['network'] + r['jitter']:.1f}%"]
    if r.get("latency") is not None:
        note.append(f"延遲 {r['latency']:.0f} ms")
    if r.get("lost"):
        note.insert(0, "中途斷線")
    return f"{quality_name(r.get('quality', ''))}　{length}", "　".join([r.get("at", "")[5:], *note])


def stream_advice(r):
    """太多畫面沒有顯示出來時的建議；很短的串流不準，不提。"""
    bad = r["network"] + r["jitter"] if r else 0
    if not r or r["seconds"] < 60 or bad < 3:
        return ""
    easier = EASIER.get(r["quality"])
    return f"上次有 {bad:.1f}% 的畫面沒有顯示出來，" + (
        f"改用「{quality_name(easier)}」會比較順。" if easier else "靠近路由器或改用網路線會比較順。")


def frame_problem(data, width, height):
    """鏡頭拍到的一張 RGBA 影像有沒有內容。回傳問題，正常是空字串。"""
    if len(data) < width * height * 4 or not width:
        return "影像不完整"
    step = max(4, len(data) // 4 // 4000 * 4)   # 平均取約四千點
    light = [(data[i] + data[i + 1] + data[i + 2]) / 3 for i in range(0, len(data) - 3, step)]
    average = sum(light) / len(light)
    if average < 6:
        return "畫面全黑，鏡頭可能被遮住"
    return "" if sum(abs(x - average) for x in light) / len(light) > 1.5 else "畫面沒有內容"


def touch_problem(offsets, limit=60):
    """每次點擊和目標中心的距離（像素；None 是略過）→ (問題, 說明)。"""
    done = [d for d in offsets if d is not None]
    note = f"最多偏 {max(done):.0f} 像素" if done else ""
    if len(done) < len(offsets):
        return f"{len(offsets) - len(done)} 個位置點不到", note
    return ("位置不準" if max(done) > limit else ""), note


def read_selftest():
    try:
        got = json.loads(read_line(SELFTEST_FILE))
        return {"version": str(got["version"]), "at": str(got["at"]), "items": [(bool(a), str(b), str(c)) for a, b, c in got["items"]]}
    except (ValueError, KeyError, TypeError):
        return None


def selftest_text(got):
    if not got:
        return "還沒做過"
    return f"版本 {got['version']}　{got['at']}\n" + "\n".join(f"[{'通過' if ok else '問題'}] {name}　{note}".rstrip() for ok, name, note in got["items"])


REPORT = "Phosphor 回報"


def report_text(when=None):
    """查問題用的紀錄，全部放在一個文字檔。網址後面的參數不寫進去。"""
    parts = [("版本", read_line("/etc/phosphor-version") or "?"), ("系統檢查", run(["surface-check"])[1]),
             ("自我檢查", selftest_text(read_selftest())),
             ("串流成績", "\n".join("　".join(stream_text(r)) for r in read_streams()[-20:]) or "沒有"),
             ("設定", "\n".join(f"{n}：{read_line(os.path.join(CONF, n)) or '預設'}" for n in ("mode", "quality", "portrait", "auto", "motion", "update"))),
             ("更新", read_line(UPDATE_STATUS) or "沒有"), ("硬碟", read_line(DISK_STATUS) or "沒有"),
             ("沒有正常執行的服務", run(["systemctl", "--failed", "--no-legend", "--plain"])[1] or "沒有"),
             ("系統警告", run(["journalctl", "-b", "-p", "warning", "-n", "80", "--no-pager"])[1])]
    state = os.path.dirname(LOG_FILE)
    parts += [(name, log_tail(os.path.join(state, name), 60)) for name in ("moonlight.log", "sway.log", "libcamera.log")]
    text = "\n\n".join(f"== {title}\n{body}" for title, body in parts)
    head = time.strftime("%Y-%m-%d %H:%M", time.localtime(when)) + "　可能含有網路和裝置名稱，不要公開張貼。\n\n"
    return head + re.sub(r"(https?://[^\s?\"']+)\?[^\s\"']*", r"\1?…", text) + "\n"


def save_report(home=None, when=None):
    """存到第一個可以瀏覽的位置（有資料碟就是資料碟，主電腦看得到）。回傳 (是否成功, 說明)。"""
    name, folder = files.places(home or os.path.expanduser("~"))[0]
    title = REPORT + time.strftime(" %Y-%m-%d %H%M", time.localtime(when)) + ".txt"
    try:
        with open(os.path.join(folder, title), "w", encoding="utf-8", newline="\r\n") as f:   # 主電腦是 Windows
            f.write(report_text(when))
    except OSError as e:
        return False, f"沒有存下來：{e.strerror}"
    return True, f"已存到「{name}」：{title}"


def sleep_now():
    """讓 swayidle 馬上當成沒有人在操作（平常要等 5 秒），之後一碰就會亮屏。沒有成功就不能熄屏，否則會叫不醒。"""
    time.sleep(.2)      # 等按電源鍵這個操作處理完
    run(["pkill", "-USR1", "-x", "swayidle"])
    for _ in range(15):
        if os.path.exists(IDLE_FILE):
            return True
        time.sleep(.1)
    return False


class Auto:
    """決定何時自動連線、熄屏和喚醒。只做判斷，不碰畫面，所以能直接測試。時間單位是秒。"""
    BLANK_AFTER = 600   # 沒有串流也沒有操作多久後熄屏
    START_LIMIT = 45    # 開始串流多久還沒有畫面就算失敗
    TRIES = 3           # 連續失敗幾次後，改成久一點才試一次
    RETRY = 10
    LATER = 300
    MISSES = 3          # 連續幾次找不到才算離線，避免 Wi-Fi 偶爾漏一次就誤判

    def __init__(self):
        self.online = self.blank = self.hold = self.eager = False
        self.mode = None
        self.since = None   # 目前狀態從何時開始
        self.misses = self.tries = self.next_try = 0

    def step(self, now, online, idle, mode, enabled, free):
        """mode：None、stream、gui、browser，或陪伴模式的 mate（連著主電腦）、apart（沒連上）。idle：沒有操作的秒數。free：畫面閒著，可以自動連線。

        回傳 connect、blank、wake、try 或 None。try 是熄屏時久久試一次，有畫面才亮屏，免得半夜一直亮。
        """
        self.misses = 0 if online else self.misses + 1
        if self.online and self.misses < self.MISSES:
            online = True
        if online and not self.online:   # 主電腦剛上線
            self.hold, self.tries, self.next_try = False, 0, now
        # 久久試一次的連線不算操作，否則每次都重新計時，永遠不會熄屏
        late = online == self.online and self.tries > self.TRIES
        if self.since is None or (online, mode) != (self.online, self.mode) and not late:
            self.since = now
        self.online, self.mode = online, mode

        if mode in ("stream", "mate"):   # mate：陪伴模式連著主電腦，和串流一樣一直亮著
            return None
        if self.blank and idle < 5:
            self.blank, self.hold, self.eager, self.tries = False, False, online and mode is None, 0
            return "wake"
        quiet = min(now - self.since, idle) >= self.BLANK_AFTER
        if mode is None and online and enabled and not self.hold \
                and now >= self.next_try and (free or self.blank or self.eager):
            self.tries += 1
            if self.blank and self.tries > self.TRIES:
                return "try"
            self.blank = self.eager = False
            return "connect"
        # Moonlight 開著而主電腦在線時可能正在串流，不要熄屏
        if quiet and not self.blank and not (mode == "gui" and online):
            self.blank = True
            return "blank"
        return None

    def rest(self):
        """使用者自己按電源鍵熄屏。主電腦重新上線或有人碰螢幕以前，不要自動連線而亮起來。"""
        self.blank = self.hold = True

    def started(self):
        """使用者自己按了連線。"""
        self.hold, self.tries = False, 0

    def ended(self, now, lasted, retry):
        """連線結束。retry：意外中斷，要自動重試；否則等主電腦重新上線或熄屏後再碰一下。"""
        if lasted >= 60:
            self.tries = 0
        self.next_try = now + (self.RETRY if self.tries < self.TRIES else self.LATER)
        self.hold = not retry


WIFI_OFF = "未連線"


def wifi_text(nets):
    now = next((n for n in nets if n["active"]), None)
    return f"{now['ssid']}　{now['band']}　{now['signal']}%" if now else WIFI_OFF


POWER = "/sys/class/power_supply"


def read_battery(base=None):
    """回傳 (電量百分比, 狀態)；沒有電池就是 None。"""
    for path in sorted(glob.glob(os.path.join(base or POWER, "BAT*"))):
        level = read_line(os.path.join(path, "capacity"))
        if level.isdigit():
            return int(level), read_line(os.path.join(path, "status"))
    return None


SHUTDOWN_LEVEL, SHUTDOWN_WAIT = 3, 30   # 電量降到 3% 就自動關機；先提醒，30 秒後才關


def battery_empty(battery):
    return bool(battery) and battery[0] <= SHUTDOWN_LEVEL and battery[1] == "Discharging"


def battery_text(battery):
    if not battery:
        return "關機、重新開機"
    return f"電量 {battery[0]}%" + ("　充電中" if battery[1] == "Charging" else "")


class BatteryAlert:
    """決定何時提醒電量不足：降到 20%、10%、5% 時各提醒一次，接上電源後重新計算。"""
    LEVELS = (20, 10, 5)

    def __init__(self):
        self.told = 101

    def step(self, battery):
        """回傳要提醒的電量、"hide"（已接上電源，收起提示），或 None。"""
        if not battery:
            return None
        level, status = battery
        if status in ("Charging", "Full", "Not charging"):
            self.told = 101
            return "hide"
        mark = min((x for x in self.LEVELS if level <= x), default=101)
        if mark < self.told:
            self.told = mark
            return level
        return None


def brightness_percent(line):
    """「亮度 最大值」換成 0 到 100。和 surface-brightness 用同樣的曲線，最暗的 1% 算 0。"""
    m = re.fullmatch(r"(\d+) ([1-9]\d*)", line)
    if not m:
        return None
    low = .01 ** .25
    return round(min(1, max(0, ((int(m[1]) / int(m[2])) ** .25 - low) / (1 - low))) * 100)


def parse_check(text):
    """surface-check 的輸出 → [[狀態, 項目, 說明]]。狀態是 on（通過）、bad（問題）或空字串（資訊）。"""
    items = []
    for line in text.splitlines():
        m = re.match(r"\[(通過|問題|資訊)\] (.+)", line)
        if m:
            items.append([{"通過": "on", "問題": "bad"}.get(m[1], ""), m[2].strip(), ""])
        elif items and line.strip():
            items[-1][2] = (items[-1][2] + "　" + line.strip()).strip()
    return items


def wifi_note(net):
    parts = ["已連線"] if net["active"] else []
    return "　".join(parts + ([] if net["secure"] else ["不需密碼"]) + [net["band"], f"{net['signal']}%"])


def run(args, stdin=None, timeout=60):
    """執行指令，回傳 (是否成功, 輸出)。"""
    try:
        p = subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)


# 觸控鍵盤。整個鍵盤寬 20 格，一般按鍵 2 格；每頁前四排，最後一排另外排
LETTERS = ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"]
SYMBOLS = ["1234567890", "!@#$%^&*()", "_+=[]{}\\|/", ";:'\"<>?,"]


def key_layout(letters):
    """回傳 [(字元或功能, 欄, 列, 寬)]。功能：shift、delete、page、space、ok。"""
    keys = []
    for row, chars in enumerate(LETTERS if letters else SYMBOLS):
        col = (3 if letters else 0) if row == 3 else 10 - len(chars)
        keys += [(ch, col + 2 * i, row, 2) for i, ch in enumerate(chars)]
    if letters:
        keys += [("shift", 0, 3, 3), ("delete", 17, 3, 3)]
        last = [("page", 3), ("-", 2), ("space", 8), (".", 2), ("ok", 5)]
    else:
        keys += [("delete", 16, 3, 4)]
        last = [("page", 3), ("-", 2), ("`", 2), ("~", 2), ("space", 4), (".", 2), ("ok", 5)]
    col = 0
    for name, width in last:
        keys.append((name, col, 4, width))
        col += width
    return keys
