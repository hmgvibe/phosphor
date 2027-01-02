"""陪伴模式：不傳畫面，只顯示主電腦送來的資料。這裡是進出、外框、手勢、啟動台和配對，三個畫面的內容在 faces.py。
版面照設計稿（1368 × 912）放大一倍。資料在 mate.py，圖在 draw.py，連線在 peer.py。"""
import os
import time

from gi.repository import GLib, Gtk, Pango

from . import core, mate
from .faces import CARDS, css, fill, glyph, picture, SIDE_GAP, sign, sized, TOOLS
from .widgets import box, button, label, segments, set_text, switch

FACES = [("auto", "自動"), ("clock", "時鐘"), ("game", "遊戲"), ("media", "媒體")]
PLACE = {"report": "game", "idle": "game", "music": "media", "video": "media", "quiet": "media"}     # 每種畫面屬於哪一個切換鍵
SWIPE = 140


class Companion:
    # ---- 進出 ----
    def mate_page(self):
        """打開陪伴模式。熄屏後再亮起來也會回到這裡。"""
        self.mated = True            # 要先輸入 PIN 的話，解鎖後會回到這裡
        if self.needs_pin():
            self.home()
            return
        self.live, self.popup = None, False
        self.stop_camera()
        if not self.mate:            # 解鎖以後才讀得到存檔
            self.mate = mate.Mate(os.path.join(core.CONF, "companion.json"))
        self.duo = {"pick": "auto", "card": "todo", "way": "down", "tool": "note", "face": None, "open": False, "place": "pc", "form": None, "sure": None, "focus": None, "subject": None,
                    "big": False, "turn": 0.0, "grab": None, "beat": [], "typing": False, "lyric": 0, **(self.mate_memory or {})}
        self.mate_listen()
        self.trail = []
        self.mate_build()

    def mate_listen(self):
        try:
            self.peer.start()
        except OSError:
            self.mate_say("無法等待主電腦連線，請重新開機再試")

    def mate_leave(self):
        """回到主畫面：不再聽主電腦的連線，配對到一半也取消。"""
        if self.mated:
            self.auto.hold = True        # 和自己離開串流一樣，主電腦重新上線以前不要又自動進去
        self.mated, self.mate_memory, self.pairing_page = False, None, None
        self.peer.stop()
        if self.mate:
            self.mate.hear("down", {}, time.monotonic())

    def mate_gone(self):
        """離開這個畫面（包括熄屏），由 stop_camera 呼叫。"""
        if self.duo:
            self.mate_memory = {k: self.duo[k] for k in ("pick", "card", "way", "tool", "place", "big")}
            self.duo = None
            self.mate.book.save()

    def mate_heard(self, kind, body):
        """主電腦送來的資料，已經回到畫面的執行緒。"""
        if kind in ("code", "paired", "pair-failed"):
            self.mate_pairing(kind, body)
            return
        if not self.mate or not self.mated:      # 已經離開，這是還在路上的
            return
        self.mate.hear(kind, body, time.monotonic())
        if kind == "up" and self.auto.blank and not self.auto.hold and not self.needs_pin():     # 主電腦開機了，跟著亮起來
            self.auto.blank = False
            self.background(lambda: core.run(["surface-brightness", "on"]), lambda _: None)
            self.mate_page()
        if not self.duo:
            return
        if kind == "done" and not body.get("ok"):
            self.mate_say({"run": "主電腦打不開這個程式", "shot": "截圖沒有成功", "seek": "這個播放器不能跳轉"}.get(body.get("do"), "主電腦沒有照做，請再試一次"))
        if kind == "done" and body.get("do") == "shot" and self.duo.get("shot"):
            self.duo["shot"]("已截圖" if body.get("ok") else "截圖")
        if kind in ("up", "down", "apps") and self.duo["open"]:
            self.mate_sheet()
        if kind in ("up", "down") and self.duo["face"] == "idle":       # 重新連上後要再要一次用量
            self.mate_show()
        self.mate_look_up()
        self.mate_update()

    def mate_say(self, text):
        row = box(False)
        row.add_css_class("toast")
        row.append(label(text, margin_end=20))
        self.float_on("mate", row, 4)

    def mate_second(self):
        """每秒一次，由 tick 呼叫。熄屏或在其他頁面時，計時器也照常走。"""
        if not self.mate:
            return
        if self.mate.timer.finished(time.monotonic()):
            if self.auto.blank and self.mated and not self.needs_pin():
                self.auto.blank = False
                self.background(lambda: core.run(["surface-brightness", "on"]), lambda _: None)
                self.mate_page()
            row = box(False, gap=36)
            row.add_css_class("toast")
            row.append(label(mate.span_text(self.mate.timer.total) + "到了"))
            row.append(button("知道了", lambda: self.float_off("timer")))
            self.float_on("timer", row, 0)
        if self.duo:
            self.mate_update()

    # ---- 畫面 ----
    def mate_face(self):
        """現在要顯示哪一個：clock、game、report、music、video，以及沒有內容時的 quiet、idle。"""
        m, pick = self.mate, self.duo["pick"]
        if pick == "auto":
            return m.face(time.monotonic())
        if pick == "game":
            return "game" if m.run else "report" if m.book.report else "idle"
        if pick == "media":
            return m.media["kind"] if m.media else "quiet"
        return "clock"

    def mate_update(self):
        """資料有變或過了一秒。畫面不同才重建，否則只更新文字和圖。"""
        if self.mate_face() != self.duo["face"] or self.mate_subject() is not self.duo["subject"]:
            if self.duo["typing"]:       # 正在寫字，寫完再換
                return
            self.mate_show("enter-wake")
            return
        for f in list(self.duo["beat"]):
            f()

    def mate_subject(self):
        """同一種畫面裡換了對象（另一款遊戲、新的報告）也要重建。"""
        return {"game": self.mate.run, "report": self.mate.book.report}.get(self.mate_face())

    def mate_mode(self):
        """給自動熄屏判斷：畫面開著而且主電腦連著就一直亮著；其他時候（沒連上、熄屏中、要先輸入 PIN）和平常一樣。"""
        return None if not self.mated or not self.mate else "mate" if self.mate.online and self.duo else "apart"

    def mate_build(self, *_):
        """整個畫面：上面一列狀態、中間的內容、下面的切換鍵和啟動台。轉向時重建。"""
        duo = self.duo
        duo.pop("sheet", None)       # 轉向時整個畫面都是新的，舊的啟動台已經不在了
        column = box(gap=48, margin_top=80, margin_bottom=96)
        head = box(False, gap=24, margin_start=SIDE_GAP, margin_end=SIDE_GAP)
        head.set_size_request(-1, 112)
        duo["dot"], duo["who"], duo["hour"] = label("●", "dot"), label("", "state", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END), sized("", 56)
        for w in (duo["dot"], duo["who"]):
            head.append(w)
        if not self.peer.known():
            head.append(button("配對連接助手", self.mate_pair, "small"))
        head.append(duo["hour"])
        duo["body"] = box(gap=0, vexpand=True)
        foot = box(False, gap=0, margin_start=SIDE_GAP, margin_end=SIDE_GAP)
        foot.set_size_request(-1, 160)
        names = [k for k, _ in FACES]
        seg, duo["faces"] = segments([n for _, n in FACES], names.index(duo["pick"]), self.mate_choose)
        css(seg, "faces").set_valign(Gtk.Align.CENTER)
        foot.append(seg)
        foot.append(box(hexpand=True))
        foot.append(sign("apps", 68, self.mate_open, "啟動台", "icon", "round"))
        for w in (head, duo["body"], foot):
            column.append(w)
        duo["page"], duo["column"], duo["foot"] = css(Gtk.Overlay(child=column), "mate"), column, foot
        self.mate_gestures(duo["page"])
        self.shapes = ()
        self.win.set_child(duo["page"])
        self.win.set_focus(None)
        self.shapes = (lambda _: self.duo is duo and self.mate_build(),)
        self.mate_show()
        if duo["open"]:
            self.mate_sheet()

    def mate_choose(self, index):
        face = FACES[index][0]
        if face != self.duo["pick"]:
            self.duo["pick"] = face
            self.mate_show("enter-wake")

    def mate_show(self, effect=None):
        """換上目前該顯示的內容。"""
        duo = self.duo
        duo["face"], duo["subject"], duo["beat"], duo["shot"] = self.mate_face(), self.mate_subject(), [self.mate_head], None
        w = {"clock": self.mate_clock, "game": self.mate_game, "idle": self.mate_idle, "report": self.mate_report,
             "music": self.mate_music, "video": self.mate_video, "quiet": self.mate_quiet}[duo["face"]]()
        w.set_vexpand(True)
        if effect:
            w.add_css_class(effect)
        fill(duo["body"], w)
        self.peer.send("watch", to=int(duo["face"] == "idle"))
        for f in list(duo["beat"]):
            f()

    def mate_head(self):
        duo, m, now = self.duo, self.mate, time.monotonic()
        late = m.run and m.run.late(now)
        minutes = int(m.run.played(now) // 60) if m.run else 0
        if duo["face"] == "game":
            text = f"{m.run.name}　{'已經玩了 ' + mate.length_text(minutes) if minutes else '剛開始'}" + ("　主電腦斷線了" if not m.online else "")
        elif duo["face"] == "report":
            text = f"{m.book.report['name']}　{'剛剛結束，碰一下回時鐘' if duo['pick'] == 'auto' else '上一場'}"
        else:
            text = m.name if m.online else "還沒配對主電腦的連接助手" if not self.peer.known() else "主電腦沒有連上"
        duo["who"].set_label(text)
        css(duo["who"], "hot", bool(duo["face"] == "game" and late))
        css(duo["dot"], "on", m.online)
        set_text(duo["hour"], "" if duo["face"] == "clock" else time.strftime("%H:%M"), 56)
        shown = PLACE.get(duo["face"], duo["face"])
        for (name, _), b in zip(FACES, duo["faces"]):
            css(b, "shown", name == shown and duo["pick"] == "auto")

    # ---- 手勢：往上滑打開啟動台，左右滑換畫面；在卡片上左右滑換卡片 ----
    def mate_gestures(self, page):
        drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        state = {}

        def begin(_, x, y):
            w, state["where"] = page.pick(x, y, Gtk.PickFlags.DEFAULT), "page"
            typing, state["blur"] = False, bool(self.duo and self.duo["typing"])
            while w:
                typing = typing or isinstance(w, (Gtk.Text, Gtk.TextView))
                if w.has_css_class("keep"):
                    state["blur"] = False
                for name in ("still", "scrolls", "sheet"):
                    if w.has_css_class(name):
                        state["where"] = name if state["where"] in ("page", "sheet") else state["where"]
                w = w.get_parent()
            if typing:
                state["where"], state["blur"] = "still", False

        def end(*_):
            """點輸入欄位以外的地方就收起鍵盤。等手指放開才收：版面會移動，太早收的話按鈕就不在手指下面了。"""
            if state.pop("blur", False):
                GLib.idle_add(lambda: (self.duo and self.duo["typing"] and self.win.set_focus(None), False)[1])

        def move(g, dx, dy):
            if state.get("where") in (None, "still") or max(abs(dx), abs(dy)) < SWIPE:
                return
            flat = abs(dx) > abs(dy)
            if state["where"] == "scrolls" and not flat:       # 讓清單自己捲動
                return
            where, state["where"] = "sheet" if state["where"] == "scrolls" else state["where"], None
            g.set_state(Gtk.EventSequenceState.CLAIMED)        # 取消底下按鈕的點擊
            self.mate_swipe(dx if flat else 0, 0 if flat else dy, where)
        drag.connect("drag-begin", begin)
        drag.connect("drag-update", move)
        drag.connect("drag-end", end)
        page.add_controller(drag)

    def mate_swipe(self, dx, dy, where="page"):
        duo = self.duo
        if not duo:
            return
        if dy:
            (self.mate_open if dy < 0 else self.mate_close)()
            return
        step = 1 if dx < 0 else -1
        if duo["open"]:
            return
        if where == "sheet" and duo["face"] in ("clock", "game"):
            key, items = ("card", CARDS) if duo["face"] == "clock" else ("tool", TOOLS)
            names = [k for k, _ in items]
            self.mate_pick(key, names[(names.index(duo[key]) + step) % len(names)])
            return
        names = ["clock", "game", "media"]
        shown = PLACE.get(duo["face"], duo["face"])
        target = names[(names.index(shown) + step) % 3]
        duo["pick"] = target
        duo["faces"][[k for k, _ in FACES].index(target)].set_active(True)
        self.mate_show("enter-next" if step > 0 else "enter-back")

    # ---- 啟動台 ----
    def mate_open(self):
        if self.duo and not self.duo["open"]:
            self.win.set_focus(None)
            self.duo["open"] = True
            self.mate_sheet("rising")

    def mate_close(self):
        duo = self.duo
        if duo and duo["open"]:
            duo["open"] = False
            for w in duo.pop("sheet", ()):
                duo["page"].remove_overlay(w)

    def mate_sheet(self, *effect):
        """從下面升起的啟動台，位置固定，最多八格。"""
        duo, m = self.duo, self.mate
        for w in duo.pop("sheet", ()):
            duo["page"].remove_overlay(w)
        place = "surface" if not m.online else duo["place"]
        shade = css(box(), "shade")
        tap = Gtk.GestureClick()
        tap.connect("released", lambda *_: self.mate_close())
        shade.add_controller(tap)
        sheet = css(box(gap=56, valign=Gtk.Align.END), "launcher")
        for name in effect:
            sheet.add_css_class(name)
        sheet.append(css(box(halign=Gtk.Align.CENTER), "handle"))
        top = box(False)

        def choose(i):
            duo["place"] = ("pc", "surface")[i]
            self.mate_sheet()
        seg, buttons = segments(["主電腦", "Surface"], int(place == "surface"), choose)
        buttons[0].set_sensitive(m.online)
        top.append(css(seg, "places"))
        top.append(box(hexpand=True))
        top.append(sign("close", 56, self.mate_close, "關閉", "round", "raised", thick=2.2))
        sheet.append(top)
        tiles = Gtk.Grid(column_homogeneous=True, row_homogeneous=True, column_spacing=40, row_spacing=40)
        items = self.mate_apps(place)
        for i in range(8):
            w = self.mate_app(*items[i]) if i < len(items) else css(box(), "nothing")
            tiles.attach(w, i % 4, i // 4, 1, 1)
        sheet.append(tiles)
        duo["sheet"] = (shade, sheet)
        duo["page"].add_overlay(shade)
        duo["page"].add_overlay(sheet)

    def mate_apps(self, place):
        """[(名稱, 圖示, 動作, 是不是會離開這個畫面)]。"""
        if place == "pc":
            apps = [(a["name"], self.mate_app_icon(a), lambda a=a: self.mate_order("run", id=a["id"]), False) for a in self.mate.apps[:8]]
            if len(apps) < 8:
                def edit():
                    self.mate_order("edit")
                    self.mate_say("已經在主電腦打開啟動台的資料夾，把捷徑放進去就會出現")
                apps.append(("新增", "plus", edit, False))
            return apps

        def stream():
            self.home()
            self.session("stream", core.read_quality())
        apps = [("延伸螢幕", "screen", stream, True)] if core.read_line(core.HOST_FILE) else []
        if core.browser_version():
            apps.append(("瀏覽器", "web", lambda: self.session("browser"), False))
        return apps + [("檔案", "files", lambda: (self.mate_leave(), self.files_page()), True), ("終端機", "terminal", lambda: self.session("terminal"), False)]

    def mate_app_icon(self, app):
        made = self.app_icons.get(app["id"])
        if not made or made[0] != app.get("icon"):
            made = self.app_icons[app["id"]] = (app.get("icon"), picture(app["icon"]) if app.get("icon") else None)
        return made[1] or "files"

    def mate_app(self, name, sign_or_picture, action, away):
        duo = self.duo
        if isinstance(sign_or_picture, str):
            mark = glyph(sign_or_picture, 120, 1.5)
        else:
            mark = Gtk.Image(paintable=sign_or_picture, pixel_size=120)
        text = label(name, ellipsize=Pango.EllipsizeMode.END, max_width_chars=14)
        inner = box(gap=32, valign=Gtk.Align.CENTER)
        inner.append(mark)
        inner.append(text)

        def go():
            if away:
                action()
                return
            text.set_label("正在打開…")
            css(b, "on")
            action()
            GLib.timeout_add(900, lambda: (self.duo is duo and self.mate_close(), False)[1])
        b = button("", go, "slab", "app")
        b.set_child(inner)
        return b

    # ---- 「主電腦」頁的設定 ----
    def mate_host(self):
        """配對的按鈕，配對後再加上歌詞的開關。"""
        def words(on):
            core.write_line(mate.LYRICS_FILE, "on" if on else "off")
            if self.mate:
                self.mate.words, self.mate.words_for = [], None
        known = self.peer.known()
        pairing = button("重新配對連接助手" if known else "配對連接助手", self.mate_pair)
        return [switch("顯示歌詞", "歌名和歌手會送到 lrclib.net 查詢", core.read_line(mate.LYRICS_FILE) == "on", words), pairing] if known else [pairing]

    # ---- 配對 ----
    def mate_pair(self):
        """和主電腦的連接助手配對：兩邊比對六位數。從「主電腦」頁或陪伴模式打開。"""
        self.stop_camera()
        self.mate_listen()
        self.peer.pair_begin()
        self.pairing_page = self.dialog(
            label("配對連接助手", "big", xalign=0),
            label("在主電腦打開「Phosphor 連接助手」，按「開始配對」。兩台要在同一個網路。\n\n正在等待主電腦…", "state", wrap=True, xalign=0),
            button("取消", self.mate_pair_end))

        def late():
            waiting = self.peer.pairing
            if self.pairing_page and waiting and not waiting["busy"] and time.monotonic() > waiting["until"]:
                self.peer.pair_cancel()
                self.mate_pairing("pair-failed", {})
            return bool(self.pairing_page)
        GLib.timeout_add_seconds(1, late)

    def mate_pair_end(self):
        self.peer.pair_cancel()
        self.pairing_page = None
        if not self.mated:
            self.peer.stop()
        (self.mate_page if self.mated else self.host_page)()

    def mate_pairing(self, kind, body):
        """配對的進度：出現數字、完成或失敗。"""
        if not self.pairing_page or not self.pairing_page.get_root():
            return
        if kind == "code":
            code, wait = body["code"], label("", "state", wrap=True, xalign=0)
            keys = box(False, homogeneous=True)

            def same():
                self.peer.pair_answer(True)
                keys.set_visible(False)
                wait.set_label(f"等待你在 {body['name']} 上按「相同」…")
            keys.append(button("不同", lambda: self.peer.pair_answer(False)))
            keys.append(button("相同", same, "main"))
            self.pairing_page = self.dialog(
                label("兩邊的數字一樣嗎？", "big", xalign=0), label(f"{code[:3]} {code[3:]}", "code"),
                label(f"{body['name']} 上也會出現六位數。一樣就在兩邊都按「相同」，不一樣請按「不同」。", "state", wrap=True, xalign=0), wait, keys)
            return
        done = kind == "paired"
        self.pairing_page = None
        self.dialog(
            label("配對完成" if done else "沒有完成配對", "big", xalign=0),
            label(f"之後打開陪伴模式，{body['name']} 就會自動連上。" if done else "數字不同、等太久，或主電腦取消了。請再試一次。", "state", wrap=True, xalign=0),
            button("完成", self.mate_pair_end, "main") if done else self.mate_retry())

    def mate_retry(self):
        row = box(False, homogeneous=True)
        row.append(button("返回", self.mate_pair_end))
        row.append(button("再試一次", self.mate_pair, "main"))
        return row
