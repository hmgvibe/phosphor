"""陪伴模式的資料：待辦、計時器、倒數日、便箋、這一場遊戲、正在播放的內容和歌詞。不碰畫面，所以能單獨測試。"""
import datetime
import http.client
import json
import os
import re
import statistics
import urllib.parse
import urllib.request

from . import core

SAVE = os.path.join(core.CONF, "companion.json")
LYRICS_FILE = os.path.join(core.CONF, "lyrics")      # 內容是 on 時才上網查歌詞
LYRICS_SITE = "https://lrclib.net/api/"
WEEK = "一二三四五六日"
HOT = 84            # 顯示卡幾度以上算偏熱
FULL = 90           # 用量幾 % 以上算接近滿載
TALLEST = 1.25      # 山最高是線距的幾倍振幅
LEVELS = 50         # 存檔時把高度分成幾級


def clock_text(seconds):
    seconds = max(0, int(seconds))
    hours = f"{seconds // 3600}:{seconds // 60 % 60:02}" if seconds >= 3600 else str(seconds // 60)
    return f"{hours}:{seconds % 60:02}"


def span_text(seconds):
    """計時器的長度：25 分鐘、3 分 30 秒、1 小時 5 分。"""
    h, m, s = seconds // 3600, seconds // 60 % 60, seconds % 60
    if m and not h and not s:
        return f"{m} 分鐘"
    return " ".join(f"{n} {unit}" for n, unit in ((h, "小時"), (m, "分"), (s, "秒")) if n)


def length_text(minutes):
    return (f"{minutes // 60} 小時 " if minutes >= 60 else "") + f"{minutes % 60} 分"


def date_text(d):
    return f"{d.year} 年 {d.month} 月 {d.day} 日　星期{WEEK[d.weekday()]}"


class Notebook:
    """使用者寫的東西。每次改動都存檔，更新系統後也會保留。"""

    def __init__(self, path=None):
        self.path = path or SAVE
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        self.todos = [[str(x[0]), bool(x[1])] for x in data.get("todos", []) if isinstance(x, list) and len(x) == 2]
        self.days = []
        for name, text in data.get("days", []):
            try:
                self.days.append((str(name), datetime.date.fromisoformat(text)))
            except ValueError:
                pass
        self.note = str(data.get("note", ""))
        self.games = {str(k): str(v) for k, v in data.get("games", {}).items()}
        self.report = data.get("report") if isinstance(data.get("report"), dict) else None

    def save(self):
        text = json.dumps({"todos": self.todos, "days": [(n, d.isoformat()) for n, d in self.days], "note": self.note,
                           "games": {k: v for k, v in self.games.items() if v.strip()}, "report": self.report}, ensure_ascii=False)
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".new", "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(self.path + ".new", self.path)
        except OSError:
            pass

    # 待辦
    def add_todo(self, text):
        if text.strip():
            self.todos.append([text.strip()[:100], False])
            self.save()

    def toggle_todo(self, index):
        self.todos[index][1] = not self.todos[index][1]
        self.save()

    def clear_done(self):
        self.todos = [t for t in self.todos if not t[1]]
        self.save()

    # 倒數日：過了的不顯示，但等到下次存檔才拿掉
    def coming(self, today=None):
        today = today or datetime.date.today()
        return sorted(((name, day, (day - today).days) for name, day in self.days if day >= today), key=lambda x: x[2])

    def add_day(self, name, day, today=None):
        self.days = [(n, d) for n, d, _ in self.coming(today)] + [(name.strip()[:30], day)]
        self.save()

    def drop_day(self, name, day):
        self.days.remove((name, day))
        self.save()


class Countdown:
    """倒計時。now 是單調時鐘的秒數。"""

    def __init__(self, total=25 * 60):
        self.total = self.left = total
        self.end = None

    @property
    def running(self):
        return self.end is not None

    def set(self, total):
        self.total = self.left = total
        self.end = None

    def toggle(self, now):
        if self.running:
            self.left, self.end = self.seconds(now), None
        else:
            self.end = now + (self.left or self.total)

    def reset(self):
        self.set(self.total)

    def seconds(self, now):
        return max(0, round(self.end - now)) if self.running else self.left

    def finished(self, now):
        """剛好時間到時回傳一次 True。"""
        if self.running and now >= self.end:
            self.left, self.end = 0, None
            return True
        return False


class Stopwatch:
    """正計時。用法和 Countdown 一樣。"""

    def __init__(self):
        self.reset()

    @property
    def running(self):
        return self.began is not None

    def toggle(self, now):
        if self.running:
            self.past, self.began = now - self.began, None
        else:
            self.began = now - self.past

    def reset(self):
        self.past, self.began = 0, None

    def seconds(self, now):
        return int(now - self.began if self.running else self.past)


class Run:
    """一場遊戲。rows[i] 是第 first + i 分鐘，每半秒一個高度；heats[i] 是那一分鐘最高的溫度。"""

    def __init__(self, name, key, played, fps, now):
        self.name, self.key, self.fps_ok = name, key, fps == "ok"
        self.start = now - played           # 換算成這台的單調時鐘
        self.first = int(played // 60)
        self.rows, self.heats, self.slow = [], [], []
        self.usual = []                     # 最近的每秒畫面數，用來判斷平常有多快
        self.total = self.count = 0
        self.worst = None                   # (FPS, 第幾分, 第幾秒)
        self.peak = None                    # (溫度, 第幾分, 第幾秒)
        self.stop = None                    # 提醒的時間：(玩到第幾秒, 選了幾分鐘)
        self.stats = {}

    def played(self, now):
        return max(0, now - self.start)

    def late(self, now):
        return bool(self.stop) and self.played(now) >= self.stop[0]

    def remind(self, minutes, now):
        """再選一次同樣的就取消。"""
        self.stop = None if self.stop and self.stop[1] == minutes and not self.late(now) else (self.played(now) + minutes * 60, minutes)

    def row(self, minute):
        while len(self.rows) <= minute - self.first:
            self.rows.append([0.0] * 120)
            self.heats.append(0)
        return self.rows[minute - self.first]

    def add(self, stats, now):
        """每秒一份。"""
        self.stats = stats
        at = self.played(now)
        minute, second = int(at // 60), int(at % 60)
        if minute < self.first:
            return
        row, i = self.row(minute), second * 2
        fps, gaps = stats.get("fps"), stats.get("gaps")
        if fps and gaps:
            self.usual = (self.usual + [fps])[-120:]
            usual = 1000 / max(1, statistics.median(self.usual))
            row[i:i + 2] = [rough(g, usual) for g in gaps[:2]]
            self.total, self.count = self.total + fps, self.count + 1
            if self.count > 5 and (self.worst is None or fps < self.worst[0]):   # 剛開始讀的幾秒不準
                self.worst = (fps, minute, second)
        elif not self.fps_ok and stats.get("gpu") is not None:                   # 讀不到 FPS 時，改畫顯示卡用量
            row[i:i + 2] = [stats["gpu"] / 100 * .8] * 2
        heat = stats.get("heat")
        if heat:
            self.heats[minute - self.first] = max(self.heats[minute - self.first], heat)
            if self.peak is None or heat > self.peak[0]:
                self.peak = (heat, minute, second)

    def report(self, now):
        """存下來給賽後報告用。太短就不存。"""
        if self.played(now) < 60 or not any(map(any, self.rows)):
            return None
        return {"name": self.name, "minutes": int(self.played(now) // 60), "first": self.first, "rows": [pack(r) for r in self.rows], "heats": self.heats,
                "fps": round(self.total / self.count) if self.count else None, "worst": self.worst, "peak": self.peak}


def rough(gap, usual):
    """這半秒裡最久的一張畫面隔了 gap 毫秒，平常是 usual 毫秒。差一倍以內看不出來，之後每多一倍就高一截。"""
    if gap <= usual * 1.6:
        return min(.06, max(0, gap / usual - 1) * .08)
    times, high = gap / usual, 0.0
    while times > 1.6:
        step = min(2, times / 1.6)
        high += .3 * (step - 1)
        times /= step
    return min(TALLEST, .06 + high)


def smooth(row):
    """一格半秒的高度往兩旁散開，突起才像山而不是針。"""
    n = len(row)
    return [max(row[i], *(row[j] * k for j, k in ((i - 1, .5), (i + 1, .5), (i - 2, .14), (i + 2, .14)) if 0 <= j < n)) for i in range(n)]


def pack(row):
    return "".join(chr(48 + round(min(v, TALLEST) / TALLEST * LEVELS)) for v in row)


def unpack(text):
    return [(ord(c) - 48) / LEVELS * TALLEST for c in text]


def squeeze(rows, heats, most):
    """玩太久時把相鄰幾分鐘併成一條線。回傳 (線, 溫度, 每條幾分鐘)。"""
    step = -(-len(rows) // most) or 1
    groups = range(0, len(rows), step)
    return [[max(v) for v in zip(*rows[i:i + step])] for i in groups], [max(heats[i:i + step]) for i in groups], step


# ---- 歌詞 ----

def parse_lyrics(text):
    """把 [分:秒] 的歌詞變成 [(第幾秒, 那一句)]，照時間排好。"""
    lines = []
    for line in text.splitlines():
        times = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", line)
        words = re.sub(r"\[[^\]]*\]", "", line).strip()
        lines += [(int(m) * 60 + float(s), words or "♪") for m, s in times]
    lines.sort(key=lambda x: x[0])
    return [x for i, x in enumerate(lines) if not (x[1] == "♪" and i and lines[i - 1][1] == "♪")]


def find_lyrics(title, artist, length, fetch=None):
    """到 lrclib.net 查歌詞，只送出歌名和歌手。找不到是空的清單。"""
    def get(what, **q):
        request = urllib.request.Request(LYRICS_SITE + what + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "Phosphor"})
        with urllib.request.urlopen(request, timeout=8) as r:
            return json.loads(r.read(2_000_000))
    fetch = fetch or get
    try:
        found = fetch("search", track_name=title, artist_name=artist)
    except (OSError, ValueError, http.client.HTTPException):
        return []
    # 同名的版本很多，挑長度最接近的；差太多的時間對不上，寧可不要
    good = [x for x in found if isinstance(x, dict) and x.get("syncedLyrics") and abs((x.get("duration") or 0) - length) <= 4] if isinstance(found, list) else []
    good.sort(key=lambda x: abs(x["duration"] - length))
    return parse_lyrics(good[0]["syncedLyrics"]) if good else []


def line_at(lines, at):
    """現在唱到第幾句；還沒開始是 0。"""
    now = 0
    for i, (start, _) in enumerate(lines):
        if start <= at + .2:
            now = i
    return now


# ---- 全部合在一起 ----

class Mate:
    """主電腦現在的狀態，由 hear() 更新。times 用單調時鐘。"""
    PAUSED = 60          # 暫停多久後，「自動」就不再停在媒體
    REPORT = 600         # 賽後報告在「自動」裡最多停留多久

    def __init__(self, path=None):
        self.book, self.timer, self.watch = Notebook(path), Countdown(), Stopwatch()
        self.online, self.name = False, ""
        self.run = self.ended = None
        self.media, self.media_at, self.paused = None, 0, 0
        self.cover = None             # (代號, 圖片內容)
        self.words, self.words_for = [], None
        self.stats, self.apps, self.audio = {}, [], {}

    def hear(self, kind, body, now):
        if kind == "up":
            self.online, self.name = True, body["name"]
        elif kind == "down":
            self.online, self.stats, self.apps, self.media = False, {}, [], None
        elif kind == "game":
            self.game(body, now)
        elif kind == "stats":
            self.stats = body
            if self.run:
                self.run.add(body, now)
        elif kind == "media":
            old, self.media = self.media, body if body.get("title") is not None else None
            self.media_at = now
            if self.media and not body["playing"] and (not old or old["playing"]):
                self.paused = now
        elif kind == "cover":
            self.cover = (body["id"], body["data"])
        elif kind in ("apps", "audio"):
            setattr(self, kind, body["list"] if kind == "apps" else body)

    def game(self, body, now):
        if body.get("name") is None:
            if self.run:
                report = self.run.report(now)
                if report:
                    self.book.report, self.ended = report, now
                    self.book.save()
            self.run = None
        elif not (self.run and self.run.key == body["id"] and abs(self.run.played(now) - body["played"]) < 30):   # 斷線後接回同一場就繼續
            self.run, self.ended = Run(body["name"], body["id"], body["played"], body.get("fps"), now), None

    def position(self, now):
        """現在播到第幾秒。"""
        m = self.media
        if not m:
            return 0
        at = m.get("at", 0) + (now - self.media_at if m["playing"] else 0)
        return max(0, min(at, m["length"])) if m["length"] else 0

    def seek(self, to, now):
        """先把自己的位置改掉，不等主電腦回覆。"""
        if self.media:
            self.media = {**self.media, "at": max(0, min(to, self.media["length"]))}
            self.media_at = now

    def face(self, now):
        """「自動」該顯示哪一個：clock、game、report、music、video。"""
        if self.online and self.run:
            return "game"
        if self.ended is not None and now - self.ended < self.REPORT:
            return "report"
        if self.media and (self.media["playing"] or now - self.paused < self.PAUSED):
            return self.media["kind"]
        return "clock"

    def want_words(self):
        """需要查歌詞的歌；不用查是 None。"""
        m = self.media
        if not m or m["kind"] != "music" or not m["title"] or not m["length"]:
            return None
        song = (m["title"], m["artist"], m["length"])
        return song if song != self.words_for else None
