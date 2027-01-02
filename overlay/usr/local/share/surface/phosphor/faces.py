"""陪伴模式的內容：時鐘（待辦、計時器、倒數日、便箋）、遊戲和賽後報告、音樂和影片。外框、手勢和啟動台在 companion.py。"""
import base64
import datetime
import math
import subprocess
import time

from gi.repository import Gdk, GLib, Gtk, Pango

from . import core, draw, mate
from .widgets import box, button, EDGE, label, press, segments, set_ink_text, set_text

SIDE_GAP, WIDE = 112, 896            # 左右邊距、右邊卡片的寬度
TYPING = 826                         # 懸浮鍵盤在下方時占的高度
CARDS = [("todo", "待辦"), ("timer", "計時器"), ("days", "倒數日"), ("note", "便箋")]
TOOLS = [("note", "筆記"), ("control", "控制"), ("time", "時間")]


def css(w, name, on=True):
    (w.add_css_class if on else w.remove_css_class)(name)
    return w


def fill(holder, *items):
    while holder.get_first_child():
        holder.remove(holder.get_first_child())
    for w in items:
        holder.append(w)


def canvas(width, height, paint, **kw):
    """paint(cr, 寬, 高)。"""
    w = Gtk.DrawingArea(**kw)
    w.set_size_request(width, height)
    w.set_can_target(False)
    w.set_draw_func(lambda _, cr, a, b: paint(cr, a, b))
    return w


def glyph(name, size, thick=1.8):
    """跟著文字顏色的圖示。"""
    w = Gtk.DrawingArea(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    w.set_size_request(size, size)
    w.set_can_target(False)

    def paint(area, cr, *_):
        c = area.get_color()
        cr.set_source_rgba(c.red, c.green, c.blue, c.alpha)
        draw.icon(cr, name, size, thick)
    w.set_draw_func(paint)
    return w


def sign(name, size, action, tip, *css_names, thick=1.8):
    """只有圖示的按鈕。"""
    b = button("", action, *css_names)
    b.set_child(glyph(name, size, thick))
    b.set_tooltip_text(tip)
    b.set_valign(Gtk.Align.CENTER)
    return b


def sized(text, px, *css_names, line=1, thin=False, **kw):
    w = label(text, *css_names, **kw)
    set_text(w, text, px, line, thin)
    return w


def picture(data):
    """圖片內容變成 GTK 的圖；壞掉就是 None。"""
    try:
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(data)))
    except (GLib.Error, ValueError):
        return None


def round_cover(texture, size):
    """先縮成圓形的圖，轉動時才不用每次重新縮放。"""
    import cairo
    down = Gdk.TextureDownloader.new(texture)
    data, stride = down.download_bytes()
    whole = cairo.ImageSurface.create_for_data(bytearray(data.get_data()), cairo.FORMAT_ARGB32, texture.get_width(), texture.get_height(), stride)
    made = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr, k = cairo.Context(made), size / min(texture.get_width(), texture.get_height())
    cr.arc(size / 2, size / 2, size / 2, 0, draw.TAU)
    cr.clip()
    cr.scale(k, k)
    cr.set_source_surface(whole, (size / k - texture.get_width()) / 2, (size / k - texture.get_height()) / 2)
    cr.get_source().set_filter(cairo.FILTER_BEST)
    cr.paint()
    return made


class Faces:
    # ---- 輸入文字 ----
    def mate_typing(self, w, lift=True):
        """碰到輸入欄位時叫出懸浮鍵盤。lift：欄位在下半部，把內容往上縮，才不會被鍵盤擋住。"""
        focus = Gtk.EventControllerFocus()

        def enter(*_):
            duo = self.duo
            duo["typing"] = True
            if lift:
                duo["foot"].set_visible(False)
                duo["column"].set_margin_bottom(TYPING + 24)
                if duo["face"] == "game" and not self.tall:      # 卡片原本比剩下的空間高，不縮的話上面會超出螢幕
                    duo["card-box"].set_size_request(WIDE, 720)
                    duo["numbers"].set_visible(False)            # 數字也放不下，會和上面的標題疊在一起
            if not self.keyboard:
                try:
                    self.keyboard = subprocess.Popen(["surface-keyboard"])
                except OSError:
                    self.mate_say("懸浮鍵盤無法啟動，請接上實體鍵盤")

        def leave(*_):
            duo = self.duo
            if duo:
                duo["typing"] = False
                duo["foot"].set_visible(True)
                duo["column"].set_margin_bottom(96)
                if duo["face"] == "game" and not self.tall:
                    duo["card-box"].set_size_request(WIDE, 1280)
                    duo["numbers"].set_visible(True)
                self.mate.book.save()
        focus.connect("enter", enter)
        focus.connect("leave", leave)
        w.add_controller(focus)
        return w

    def mate_pad(self, text, hint, changed):
        """一整張可以寫字的紙。"""
        words = Gtk.TextBuffer()
        words.set_text(text, -1)
        view = Gtk.TextView(buffer=words, wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        empty = label(hint, "hint", halign=Gtk.Align.START, valign=Gtk.Align.START, visible=not text, can_target=False)

        def edit(*_):
            now = words.get_property("text")
            empty.set_visible(not now)
            changed(now)
        words.connect("changed", edit)
        pad = Gtk.Overlay(child=Gtk.ScrolledWindow(child=self.mate_typing(view), vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), vexpand=True)
        pad.add_css_class("pad-paper")
        pad.add_overlay(empty)
        return pad

    # ---- 卡片 ----
    def mate_sheet_card(self, key, items, content):
        """上面一排圖示、下面是內容的卡片。content(哪一張) 回傳內容。"""
        duo, tall = self.duo, self.tall
        card, hold = css(box(gap=40), "sheet"), box(gap=0, vexpand=True)
        tabs = box(False, gap=16)

        def draw_tabs():
            fill(tabs)
            for name, text in items:
                on = name == duo[key]
                b = button("", lambda name=name: self.mate_pick(key, name), "tab", *(["on"] if on else []))
                inner = box(False, gap=24, halign=Gtk.Align.CENTER)
                wide = on or tall or len(items) == 3
                clock = next((t for t in (self.mate.timer, self.mate.watch) if t.running), None) if key == "card" and name == "timer" and not on else None
                if clock:       # 看別張卡片時也知道還剩多久；沒有倒計時才顯示正計時
                    left = label("", "left")
                    duo["beat"].append(lambda left=left, clock=clock: left.set_label(mate.clock_text(clock.seconds(time.monotonic()))))
                    inner.append(left)
                else:
                    inner.append(glyph({"note": "note"}.get(name, name), 56))
                if wide and not clock:
                    inner.append(label(text))
                b.set_child(inner)
                b.set_hexpand(wide)
                b.set_tooltip_text(text)
                tabs.append(b)

        def show():
            duo["beat"] = [self.mate_head, *duo.get("under", [])]
            draw_tabs()
            fill(hold, content(duo[key]))
            for f in list(duo["beat"]):
                f()
        duo["card-show"] = show
        card.append(tabs)
        card.append(hold)
        return card

    def mate_pick(self, key, name):
        self.duo.update({key: name, "form": None, "sure": None})
        self.duo["card-show"]()

    def mate_clock(self):
        duo, tall = self.duo, self.tall
        w = box(tall, gap=96, margin_start=SIDE_GAP - EDGE, margin_end=SIDE_GAP)
        left = box(gap=8, hexpand=True, valign=Gtk.Align.START if tall else Gtk.Align.END)
        date, clock = label("", "dim", xalign=0), label("", xalign=0)

        def beat():
            now, t = time.strftime("%H:%M"), time.localtime()
            if clock.get_label() != now:
                set_ink_text(clock, now, 680 if tall else 560, 0, True)
                set_ink_text(date, f"{t.tm_mon} 月 {t.tm_mday} 日　星期{mate.WEEK[t.tm_wday]}", 64)
        duo["under"] = [beat]
        left.append(date)
        left.append(clock)
        card = self.mate_sheet_card("card", CARDS, lambda name: {"todo": self.mate_todo, "timer": self.mate_timer, "days": self.mate_days, "note": self.mate_note}[name]())
        card.set_size_request(-1 if tall else WIDE, -1)
        if tall:
            card.set_margin_start(EDGE)
            card.set_vexpand(True)
        w.append(left)
        w.append(card)
        duo["card-show"]()
        return w

    def mate_todo(self):
        book, w, rows = self.mate.book, box(gap=24), box(gap=0)

        def show():
            fill(rows)
            for i, (text, done) in enumerate(book.todos):
                b = button("", lambda i=i: (book.toggle_todo(i), show()), "line", *(["done"] if done else []))
                line = box(False, gap=40)
                mark = css(box(valign=Gtk.Align.CENTER), "check")
                mark.append(glyph("tick", 64, 2.4))
                line.append(mark)
                line.append(label(text, xalign=0, hexpand=True, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR))
                b.set_child(line)
                rows.append(b)
            count = sum(d for _, d in book.todos)
            if count:
                rows.append(button(f"清除 {count} 件已完成", lambda: (book.clear_done(), show()), "quiet"))
            if not book.todos:
                rows.append(label("沒有待辦", "dim", margin_top=40))
        show()
        entry = Gtk.Entry(placeholder_text="新增一件", hexpand=True)

        def add(*_):
            book.add_todo(entry.get_text())
            entry.set_text("")
            show()
        entry.connect("activate", add)
        line = box(False, gap=24)
        line.append(css(self.mate_typing(entry), "slot"))
        line.append(sign("plus", 60, add, "加入", "round", "raised", "keep", thick=2.2))
        w.append(css(Gtk.ScrolledWindow(child=rows, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), "scrolls"))
        w.append(line)
        return w

    def mate_timer(self):
        """倒計時是圓環，正計時只有數字；兩個可以同時走。"""
        duo, w, hold = self.duo, box(gap=32), box(gap=32, vexpand=True)
        if duo["form"]:
            return self.mate_length()
        now, view = {}, {"down": self.mate_countdown, "up": self.mate_stopwatch}

        def turn(i):
            duo["way"] = ("down", "up")[i]
            items, now["beat"] = view[duo["way"]]()
            fill(hold, *items)
            now["beat"]()
        seg, _ = segments(["倒計時", "正計時"], int(duo["way"] == "up"), turn)
        w.append(css(seg, "ways"))
        seg.set_halign(Gtk.Align.CENTER)
        w.append(hold)
        turn(int(duo["way"] == "up"))
        duo["beat"].append(lambda: now["beat"]())
        return w

    def mate_timer_keys(self, timer, beat):
        keys = box(False, gap=24, homogeneous=True)
        go = button("", lambda: (timer.toggle(time.monotonic()), beat()), "pill", "main")
        again = button("重設", lambda: (timer.reset(), beat()), "pill", "raised")
        keys.append(go)
        keys.append(again)
        return keys, go, again

    def mate_countdown(self):
        duo, timer, size = self.duo, self.mate.timer, 600 if self.tall else 504
        ring = canvas(size, size, lambda cr, *_: draw.dial(cr, size, timer.seconds(time.monotonic()) / timer.total))
        clock, note = sized("", 152, line=0, thin=True), label("", "dim")
        middle = box(gap=28, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        middle.append(clock)
        middle.append(note)
        dial = Gtk.Overlay(child=ring, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True)
        dial.add_overlay(middle)
        choices, presets = box(False, gap=16, homogeneous=True), {}
        for n in (5, 15, 25, 45):
            presets[n * 60] = button(str(n), lambda n=n: (timer.set(n * 60), beat()), "pill", "short")
            presets[n * 60].set_tooltip_text(f"{n} 分鐘")

        def custom():
            duo["form"] = {"time": [timer.total // 3600, timer.total // 60 % 60, timer.total % 60]}
            duo["card-show"]()
        other = button("自訂", custom, "pill", "short")
        for b in (*presets.values(), other):
            choices.append(b)

        def beat():
            left = timer.seconds(time.monotonic())
            used = left < timer.total
            text = mate.clock_text(left).rjust(5, "0")
            set_text(clock, text, 152 if len(text) < 6 else 112, 0, True)
            ring.queue_draw()
            note.set_label("時間到" if left == 0 else "計時中" if timer.running else "已暫停" if used else mate.span_text(timer.total))
            go.set_label("暫停" if timer.running else "再來一次" if left == 0 else "繼續" if used else "開始")
            again.set_visible(used or timer.running)
            for n, b in presets.items():
                css(b, "on", timer.total == n)
            css(other, "on", timer.total not in presets)
        keys, go, again = self.mate_timer_keys(timer, lambda: beat())
        return (dial, choices, keys), beat

    def mate_stopwatch(self):
        watch = self.mate.watch
        clock = sized("", 256, line=0, thin=True, vexpand=True, valign=Gtk.Align.CENTER)

        def beat():
            past = watch.seconds(time.monotonic())
            text = mate.clock_text(past).rjust(5, "0")
            set_text(clock, text, 256 if len(text) < 6 else 184, 0, True)
            go.set_label("暫停" if watch.running else "繼續" if past else "開始")
            again.set_visible(bool(past) or watch.running)
        keys, go, again = self.mate_timer_keys(watch, lambda: beat())
        return (clock, keys), beat

    def mate_length(self):
        """自訂倒計時的長度，最長 23 小時 59 分 59 秒。"""
        duo, timer, w = self.duo, self.mate.timer, box(gap=32, vexpand=True)
        form, show, parts = duo["form"], duo["card-show"], []
        units = (("時", 24), ("分", 60), ("秒", 60))
        hint = label("", "dim", vexpand=True)
        save = button("設定", lambda: (timer.set(total()), duo.update(form=None), show()), "pill", "main")

        def total():
            h, m, s = form["time"]
            return h * 3600 + m * 60 + s

        def ready():
            for n, part in zip(form["time"], parts):
                part.set_label(str(n))
            hint.set_label(mate.span_text(total()) or "至少 1 秒")
            save.set_sensitive(total() > 0)

        def spin(i, by):
            form["time"][i] = (form["time"][i] + by) % units[i][1]
            ready()
        wheels = box(False, gap=24, homogeneous=True)
        for i, (unit, _) in enumerate(units):
            wheel, part = self.mate_wheel(unit, lambda by, i=i: spin(i, by))
            parts.append(part)
            wheels.append(wheel)
        keys = box(False, gap=24, homogeneous=True)
        keys.append(button("取消", lambda: (duo.update(form=None), show()), "pill", "raised"))
        keys.append(save)
        for x in (sized("自訂時長", 64, margin_top=24), wheels, hint, keys):
            w.append(x)
        ready()
        return w

    def mate_wheel(self, unit, spin):
        """一個數字，上下各一個箭頭，按住會連續跳。spin(加減多少)。回傳 (元件, 數字)。"""
        wheel, line, part = css(box(gap=0), "wheel"), box(False, gap=8, halign=Gtk.Align.CENTER), sized("", 76)
        line.append(part)
        line.append(label(unit, "dim"))
        arrows = []
        for name, by, tip in (("up", 1, "加一"), ("down", -1, "減一")):
            b = css(box(False), "arrow")
            mark = glyph(name, 60, 2)
            mark.set_hexpand(True)
            b.append(mark)
            b.set_tooltip_text(unit + tip)
            press(b, lambda by=by: spin(by), repeat=True)
            arrows.append(b)
        for x in (arrows[0], line, arrows[1]):
            wheel.append(x)
        return wheel, part

    def mate_days(self):
        duo, book, w = self.duo, self.mate.book, box(gap=24, vexpand=True)
        show = duo["card-show"]
        if duo["form"]:
            return self.mate_day_form()
        coming = book.coming()
        main = next((c for c in coming if c[:2] == duo["focus"]), coming[0] if coming else None)
        if main:
            name, day, left = main
            head = box(False, gap=24)
            head.append(sized(name, 64, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))

            def drop():
                if duo["sure"] == main[:2]:
                    book.drop_day(name, day)
                    duo["focus"] = duo["sure"] = None
                else:
                    duo["sure"] = main[:2]

                    def calm():
                        if self.duo is duo and duo["sure"] == main[:2]:
                            duo["sure"] = None
                            if (duo["face"], duo["card"]) == ("clock", "days"):      # 可能已經換到別的畫面
                                duo["card-show"]()
                        return False
                    GLib.timeout_add(4000, calm)
                show()
            head.append(button("確定刪除", drop, "small", "bad") if duo["sure"] == main[:2] else sign("trash", 56, drop, "刪除", "small"))
            number = box(False, gap=32)
            number.append(sized("今天" if left == 0 else str(left), 224 if left == 0 else 288, line=0, thin=left > 0, xalign=0))
            if left:
                number.append(sized("天", 64, "dim", line=0, valign=Gtk.Align.END))
            w.append(head)
            w.append(number)
            w.append(label(mate.date_text(day), "dim", xalign=0, margin_top=16))
            rows = box(gap=0, vexpand=True, valign=Gtk.Align.END)
            for other in coming:
                if other is not main:
                    b = button("", lambda o=other: (duo.update(focus=o[:2], sure=None), show()), "line")
                    line = box(False)
                    line.append(label(other[0], xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
                    line.append(label("今天" if other[2] == 0 else f"{other[2]} 天", "dim"))
                    b.set_child(line)
                    rows.append(b)
            w.append(css(Gtk.ScrolledWindow(child=rows, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), "scrolls"))
        else:
            w.append(label("還沒有倒數日", "dim", vexpand=True))

        def new():
            duo.update(form={"name": "", "day": datetime.date.today() + datetime.timedelta(1)}, sure=None)
            show()
        w.append(button("新增倒數日", new, "pill", "raised"))
        return w

    def mate_day_form(self):
        duo, book, w = self.duo, self.mate.book, box(gap=32, vexpand=True)
        form, show = duo["form"], duo["card-show"]
        entry = Gtk.Entry(text=form["name"], placeholder_text="名稱，例如旅行")
        hint, parts, wheels = label("", "dim", vexpand=True), {}, box(False, gap=24, homogeneous=True)
        save = button("加入", lambda: None, "pill", "main")

        def ready():
            form["name"] = entry.get_text()
            d, left = form["day"], (form["day"] - datetime.date.today()).days
            for unit, n in (("年", d.year), ("月", d.month), ("日", d.day)):
                parts[unit].set_label(str(n))
            hint.set_label("這一天已經過了" if left < 0 else "就是今天" if left == 0 else f"還有 {left} 天")
            save.set_sensitive(left >= 0 and bool(form["name"].strip()))

        def spin(unit, by):
            d = form["day"]
            year, month = d.year + (by if unit == "年" else 0), d.month
            if unit == "月":
                month = (month - 1 + by) % 12 + 1
            last = (datetime.date(year + month // 12, month % 12 + 1, 1) - datetime.timedelta(1)).day
            day = (d.day - 1 + by) % last + 1 if unit == "日" else min(d.day, last)
            form["day"] = datetime.date(year, month, day)
            ready()
        for unit in "年月日":
            wheel, parts[unit] = self.mate_wheel(unit, lambda by, u=unit: spin(u, by))
            wheels.append(wheel)

        def add():
            book.add_day(form["name"], form["day"])
            duo.update(form=None, focus=(form["name"].strip()[:30], form["day"]))
            show()
        save.connect("clicked", lambda *_: add())
        entry.connect("changed", lambda *_: ready())
        entry.connect("activate", lambda *_: self.win.set_focus(None))
        keys = box(False, gap=24, homogeneous=True)
        keys.append(button("取消", lambda: (duo.update(form=None), show()), "pill", "raised"))
        keys.append(save)
        for x in (css(self.mate_typing(entry, False), "slot"), wheels, hint, keys):
            w.append(x)
        ready()
        return w

    def mate_note(self):
        return self.mate_pad(self.mate.book.note, "寫點什麼…", lambda text: setattr(self.mate.book, "note", text))

    # ---- 遊戲 ----
    def mate_gauges(self):
        """顯示卡、顯存、處理器、記憶體。回傳 (元件, 更新函式)。"""
        row, rows = box(False, gap=72, homogeneous=True, margin_start=EDGE), []
        for name in ("顯示卡", "顯存", "處理器", "記憶體"):
            w, line = box(gap=12), box(False, gap=20, margin_bottom=16)
            use, more, bar = sized("", 76, line=0), sized("", 44, "dim", line=0, valign=Gtk.Align.END), css(Gtk.ProgressBar(), "slim")
            line.append(use)
            line.append(more)
            for x in (label(name, "dim", xalign=0), line, bar):
                w.append(x)
            row.append(w)
            rows.append((use, more, bar))

        def show(s):
            def share(pair):
                return round(pair[0] / pair[1] * 100) if pair and pair[1] else None
            gb = lambda pair: f"{pair[0]:g} GB" if pair else ""
            values = ((s.get("gpu"), f"{s['heat']}°" if s.get("heat") else "", (s.get("heat") or 0) >= mate.HOT), (share(s.get("vram")), gb(s.get("vram")), False),
                      (s.get("cpu"), f"{s['clock']:g} GHz" if s.get("clock") else "", False), (share(s.get("ram")), gb(s.get("ram")), False))
            for (use, more, bar), (n, text, warm) in zip(rows, values):
                set_text(use, "—" if n is None else f"{n}%", 76, 0)
                set_text(more, text, 44, 0)
                css(more, "hot", warm)
                bar.set_fraction((n or 0) / 100)
                css(bar, "hot", (n or 0) >= mate.FULL)
        return row, show

    def mate_game(self):
        duo, tall, run = self.duo, self.tall, self.mate.run
        most, width = (16, 1824) if tall else (20, 1680)
        where = {"lines": 1, "smooth": {}}

        def paint(cr, w, h):
            now = time.monotonic()
            at = run.played(now)
            minute, slot = int(at // 60), int(at % 60) * 2 + 1
            run.row(minute)
            first = max(run.first, minute - most + 1)
            rows = []
            for m in range(first, minute + 1):
                if m == minute:
                    rows.append(mate.smooth(run.rows[m - run.first]))
                else:        # 過去的線不會再變，只算一次
                    rows.append(where["smooth"].setdefault(m, mate.smooth(run.rows[m - run.first])))
            top, _, _ = draw.climb(len(rows), tall)
            draw.ridge(cr, w, top, draw.GAP, draw.PEAK, rows, [h >= mate.HOT for h in run.heats[first - run.first:]], slot)
        area = canvas(width, 1168 if tall else 1280, paint, halign=Gtk.Align.START, valign=Gtk.Align.START)
        block = box(gap=28, halign=Gtk.Align.START, valign=Gtk.Align.END, margin_start=SIDE_GAP - EDGE, can_target=False)
        block.set_size_request((1600 if tall else 1480) + EDGE, -1)
        line, fps = box(False, gap=32), label("")
        line.append(fps)
        line.append(sized("FPS" if run.fps_ok else "%　顯示卡", 60, "dim", line=0, valign=Gtk.Align.END))
        gauges, show = self.mate_gauges()
        block.append(line)
        block.append(gauges)
        state = {"now": None, "goal": None}

        def place(size, bottom):
            state["now"] = (size, bottom)
            value = run.stats.get("fps" if run.fps_ok else "gpu")
            set_ink_text(fps, "—" if value is None else str(value), size, 0, True)
            block.set_margin_bottom(bottom)

        def rise(goal):
            """多一條線時，數字慢慢往上推。"""
            start, step = state["now"], {"n": 0}

            def move():
                step["n"] += 1
                if self.duo is not duo or state["goal"] != goal or duo["face"] != "game":
                    return False
                k = 1 - (1 - step["n"] / 20) ** 3
                place(*(round(a + (b - a) * k) for a, b in zip(start, goal)))
                return step["n"] < 20
            GLib.timeout_add(33, move)

        def beat():
            minute = int(run.played(time.monotonic()) // 60)
            _, *goal = draw.climb(min(most, minute - run.first + 1), tall)
            if state["goal"] != goal:
                moving, state["goal"] = state["goal"] is not None and self.motion, goal
                if moving:
                    rise(goal)
                else:
                    place(*goal)
            else:
                place(*state["now"])
            show(run.stats)
            area.queue_draw()
        card = self.mate_sheet_card("tool", TOOLS, lambda name: {"note": self.mate_game_note, "control": self.mate_control, "time": self.mate_time}[name]())
        card.set_size_request(-1 if tall else WIDE, 992 if tall else 1280)
        card.set_halign(Gtk.Align.FILL if tall else Gtk.Align.END)
        card.set_valign(Gtk.Align.END)
        card.set_margin_end(SIDE_GAP)
        card.set_margin_start(SIDE_GAP if tall else 0)
        duo["under"], duo["card-box"], duo["numbers"] = [beat], card, block
        w = Gtk.Overlay(child=box(vexpand=True))
        for x in (area, block, card):
            w.add_overlay(x)
        duo["card-show"]()
        return w

    def mate_idle(self):
        """選了「遊戲」但沒有在玩，也沒有上一場：顯示主電腦現在的用量。"""
        w = box(gap=96, margin_start=SIDE_GAP - EDGE, margin_end=SIDE_GAP, valign=Gtk.Align.END)
        gauges, show = self.mate_gauges()
        words = box(gap=16, margin_start=EDGE)
        words.append(sized("還沒有玩過的紀錄", 96, xalign=0))
        words.append(label("在主電腦打開遊戲，這裡就會開始畫。" if self.mate.online else "連上主電腦後，打開遊戲就會開始畫。", "dim", xalign=0))
        w.append(words)
        w.append(gauges)
        gauges.set_visible(self.mate.online)
        self.duo["beat"].append(lambda: show(self.mate.stats))
        return w

    def mate_game_note(self):
        key, games = self.mate.run.key, self.mate.book.games
        return self.mate_pad(games.get(key, ""), "這款遊戲的筆記…", lambda text: games.__setitem__(key, text))

    def mate_control(self):
        m, w = self.mate, box(gap=32, homogeneous=True, vexpand=True)

        def big(name, text, action, *names):
            b = button("", action, "slab", *names)
            inner = box(False, gap=48, halign=Gtk.Align.CENTER)
            words = label(text)
            inner.append(glyph(name, 112, 1.7))
            inner.append(words)
            b.set_child(inner)
            return b, inner, words

        def mute():
            m.audio = {**m.audio, "muted": not m.audio.get("muted")}
            self.peer.send("mute", to=int(m.audio["muted"]))
            beat()
        mic, inner, words = big("mic", "", mute)
        state = {"muted": None}

        def shot():
            if self.peer.send("shot"):
                said("正在截圖…")

        def said(text):
            if self.duo and snap_words.get_root():
                snap_words.set_label(text)
                if text == "已截圖":
                    GLib.timeout_add(1500, lambda: (said("截圖"), False)[1])
        snap, _, snap_words = big("shot", "截圖", shot)
        self.duo["shot"] = said
        volume, number = box(False, gap=32, homogeneous=True), sized("", 88, line=0)

        def turn(by):
            level = max(0, min(100, (m.audio.get("volume") or 0) + by))
            m.audio = {**m.audio, "volume": level}
            self.peer.send("volume", to=level)
            beat()
        middle = box(gap=20, valign=Gtk.Align.CENTER)
        middle.append(number)
        middle.append(label("音量", "dim"))
        for x in (button("−", lambda: turn(-5), "slab", "step"), middle, button("+", lambda: turn(5), "slab", "step")):
            volume.append(x)

        def beat():
            muted, level = m.audio.get("muted"), m.audio.get("volume")
            if state["muted"] != (muted,):
                state["muted"] = (muted,)
                inner.remove(inner.get_first_child())
                inner.prepend(glyph("mute" if muted else "mic", 112, 1.7))
                words.set_label("沒有麥克風" if muted is None else "已靜音" if muted else "麥克風開著")
                mic.set_sensitive(muted is not None)
                css(mic, "danger", bool(muted))
            set_text(number, "—" if level is None else str(level), 88, 0)
        self.duo["beat"].append(beat)
        for x in (mic, snap, volume):
            w.append(x)
        return w

    def mate_time(self):
        run, w = self.mate.run, box(gap=32, vexpand=True)
        head, main, note = label("", "dim", xalign=0), sized("", 120, xalign=0), label("", "dim", xalign=0)
        top, stops, picks = box(gap=24, vexpand=True, valign=Gtk.Align.CENTER), box(False, gap=16, homogeneous=True), {}
        for x in (head, main, note):
            top.append(x)
        for n in (15, 30, 60):
            picks[n] = button(f"{n} 分", lambda n=n: (run.remind(n, time.monotonic()), beat()), "pill", "raised")
            stops.append(picks[n])

        def beat():
            now = time.monotonic()
            at, late = run.played(now), run.late(now)
            played = mate.length_text(int(at // 60)) if at >= 60 else "不到 1 分"
            head.set_label("說好的時間到了" if late else "還可以玩" if run.stop else "已經玩了")
            set_text(main, mate.length_text(math.ceil((run.stop[0] - at) / 60)) if run.stop and not late else played, 120, 1, True)
            css(main, "hot", late)
            began = time.strftime("%H:%M", time.localtime(time.time() - at))
            note.set_label("想繼續就再選一次" if late else "已經玩了 " + played if run.stop else began + " 開始")
            for n, b in picks.items():
                css(b, "main", bool(run.stop) and run.stop[1] == n and not late)
        self.duo["beat"].append(beat)
        for x in (top, label("再玩多久提醒我", "dim", xalign=0), stops):
            w.append(x)
        return w

    def mate_report(self):
        duo, tall, r = self.duo, self.tall, self.mate.book.report
        width, height = (1824, 1600) if tall else (2736, 960)
        rows, heats, step = mate.squeeze([mate.unpack(x) for x in r["rows"]], r["heats"], 150 if tall else 110)
        rows = [mate.smooth(x) for x in rows]
        marks, texts = [], []
        for spot, name, text, color in ((r["worst"], "最卡的一刻", "掉到 {}", draw.WHITE), (r["peak"], "最熱的時候", "顯示卡 {}°", draw.GOLD)):
            line = (spot[1] - r["first"]) // step if spot else -1
            if 0 <= line < len(rows):
                marks.append((line, max(3, min(116, spot[2] * 2)), color))      # 太靠邊的圈會被切掉
                texts.append((name, f"第 {spot[1] + 1} 分，" + text.format(spot[0]), color))
        hot = [h >= mate.HOT for h in heats]
        w = Gtk.Overlay(child=box(vexpand=True))
        w.add_overlay(canvas(width, height, lambda cr, a, b: draw.report(cr, a, b, rows, hot, marks), halign=Gtk.Align.START, valign=Gtk.Align.END))
        taken = []
        for (x, y), (name, text, color) in zip(draw.report_marks(rows, width, height, marks), texts):
            note = css(box(gap=0, halign=Gtk.Align.START, valign=Gtk.Align.END, can_target=False), "flag")
            note.append(label(name, *(["hot"] if color == draw.GOLD else []), xalign=0))
            note.append(label(text, xalign=0))
            note.set_size_request(560, -1)
            left, bottom = x - 640 if x > width - 820 else x + 60, min(1428 if tall else 776, max(16, height - y - 84))
            for a, b in taken:                 # 兩個標記靠太近時錯開
                if abs(a - left) < 580 and abs(b - bottom) < 180:
                    bottom = b - 190 if b >= 206 else b + 190
            taken.append((left, bottom))
            note.set_margin_start(round(left))
            note.set_margin_bottom(round(bottom))
            w.add_overlay(note)
        top = box(tall, gap=64, valign=Gtk.Align.START, margin_start=SIDE_GAP, margin_end=SIDE_GAP, can_target=False)
        played, sums = box(gap=16, hexpand=True), box(False, gap=96, valign=Gtk.Align.END)
        played.append(label("這一場玩了", "dim", xalign=0))
        played.append(sized(mate.length_text(r["minutes"]), 176, line=0, thin=True, xalign=0))
        for name, value, warm in (("平均 FPS", r["fps"], False), ("最低 FPS", r["worst"] and r["worst"][0], False), ("最高溫度", r["peak"] and f"{r['peak'][0]}°", r["peak"] and r["peak"][0] >= mate.HOT)):
            if value:
                one = box(gap=16)
                one.append(label(name, "dim", xalign=0))
                one.append(sized(str(value), 112, *(["hot"] if warm else []), line=0, thin=True, xalign=0))
                sums.append(one)
        top.append(played)
        top.append(sums)
        w.add_overlay(top)
        tap = Gtk.GestureClick()
        tap.connect("released", lambda *_: self.mate_done_report())
        w.add_controller(tap)
        return w

    def mate_done_report(self):
        if self.duo and self.duo["pick"] == "auto" and self.mate.ended is not None:
            self.mate.ended = None
            self.mate_show("enter-wake")

    # ---- 媒體 ----
    def mate_quiet(self):
        w = box(gap=16, valign=Gtk.Align.CENTER)
        w.append(sized("沒有在播放", 96))
        w.append(label("在主電腦放音樂或影片，這裡就會出現。", "dim"))
        return w

    def mate_order(self, what, **more):
        if not self.peer.send(what, **more):
            self.mate_say("主電腦沒有連上")

    def mate_seek(self, to):
        self.mate.seek(to, time.monotonic())
        self.mate_order("seek", to=round(to, 1))
        self.mate_update()

    def mate_toggle(self):
        m = self.mate
        if m.media:         # 先改自己的畫面，主電腦回覆後再對一次
            at, now = m.position(time.monotonic()), time.monotonic()
            m.media, m.media_at, m.paused = {**m.media, "at": at, "playing": not m.media["playing"]}, now, now
            self.mate_order("play")
            self.mate_update()

    def mate_texture(self):
        """目前這首的封面，還沒收到就是 None。"""
        m = self.mate
        if not m.media or not m.cover or m.cover[0] != m.media.get("cover"):
            return None
        if self.cover_made.get("id") != m.cover[0]:
            self.cover_made = {"id": m.cover[0], "texture": picture(m.cover[1])}
        return self.cover_made["texture"]

    def mate_cover(self, size):
        """會轉的圓形封面。只有它會動，每秒 20 張，才不會發熱。"""
        duo, m = self.duo, self.mate

        def paint(cr, w, h):
            texture, tone = self.mate_texture(), (m.media or {}).get("tone") or "#9aa7b4"
            cr.translate(w / 2, h / 2)
            cr.rotate(math.radians(duo["turn"]))
            cr.translate(-w / 2, -h / 2)
            if texture:
                if (size not in self.cover_made):
                    self.cover_made[size] = round_cover(texture, size)
                cr.set_source_surface(self.cover_made[size], 0, 0)
                cr.paint()
            else:
                draw.no_cover(cr, size, tone)
            draw.hole(cr, size)
        w = canvas(size, size, paint, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)

        def spin():
            if self.duo is not duo or not w.get_root():
                return False
            if m.media and m.media["playing"] and not duo["grab"] and not self.auto.blank and not self.busy:
                duo["turn"] = (duo["turn"] + 360 / 14 / 20) % 360
                w.queue_draw()
            return True
        if self.motion:
            GLib.timeout_add(50, spin)
        duo["beat"].append(w.queue_draw)
        return w

    def mate_disc(self):
        """唱片。轉一圈是 30 秒，點一下暫停。"""
        duo, m, tall = self.duo, self.mate, self.tall
        k = 1120 / 1280 if tall else 1
        state = {"drawn": None}

        def part():
            return m.position(time.monotonic()) / m.media["length"] if m.media and m.media["length"] else 0

        def paint(cr, w, h):
            cr.scale(k, k)
            state["drawn"] = (part(), (m.media or {}).get("tone"))
            draw.disc(cr, state["drawn"][0], state["drawn"][1] or "#9aa7b4")
            draw.arm(cr, state["drawn"][0])
        plate = canvas(round(1320 * k), round(1280 * k), paint)
        w = Gtk.Overlay(child=plate, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        size = round(draw.LABEL * 2 * k)
        cover = self.mate_cover(size)
        cover.set_halign(Gtk.Align.START)
        cover.set_valign(Gtk.Align.START)
        cover.set_margin_start(round((draw.CENTER[0] - draw.LABEL) * k))
        cover.set_margin_top(round((draw.CENTER[1] - draw.LABEL) * k))
        w.add_overlay(cover)
        pill = css(sized("", 112, thin=True), "flag")
        hold = box(False, halign=Gtk.Align.START, valign=Gtk.Align.CENTER, can_target=False, visible=False)
        hold.set_size_request(round(1200 * k), -1)
        hold.append(css(pill, "time"))
        pill.set_hexpand(True)
        pill.set_halign(Gtk.Align.CENTER)
        w.add_overlay(hold)

        def beat():
            old = state["drawn"]
            # 唱針很久才走一格，差不到 3 個像素就不重畫
            if old is None or abs(old[0] - part()) * (draw.OUTER - draw.INNER) > 3 or old[1] != (m.media or {}).get("tone"):
                plate.queue_draw()
        duo["beat"].append(beat)
        drag, grab = Gtk.GestureDrag(), {}

        def angle(x, y):
            return math.degrees(math.atan2(y - draw.CENTER[1] * k, x - draw.CENTER[0] * k))

        def begin(_, x, y):
            grab.update(x=x, y=y, last=angle(x, y), sum=0, far=0, at=m.position(time.monotonic()), turn=duo["turn"])

        def move(_, dx, dy):
            now = angle(grab["x"] + dx, grab["y"] + dy)
            grab["sum"] += (now - grab["last"] + 540) % 360 - 180
            grab["last"], grab["far"] = now, max(grab["far"], abs(grab["sum"]))
            if grab["far"] < 3 or not m.media or not m.media["seek"]:
                return
            duo["grab"] = max(0, min(m.media["length"] - 1, grab["at"] + grab["sum"] / 12))
            duo["turn"] = (grab["turn"] + grab["sum"]) % 360
            m.seek(duo["grab"], time.monotonic())
            set_text(pill, mate.clock_text(duo["grab"]), 112, 1, True)
            hold.set_visible(True)
            self.mate_update()

        def end(*_):
            hold.set_visible(False)
            to, duo["grab"] = duo["grab"], None
            if to is not None:
                self.mate_seek(to)
            elif grab["far"] < 3:
                self.mate_toggle()
            elif m.media and not m.media["seek"]:
                self.mate_say("這個播放器不能跳轉")
        for name, f in (("drag-begin", begin), ("drag-update", move), ("drag-end", end)):
            drag.connect(name, f)
        w.add_controller(drag)
        w.add_css_class("still")      # 手指在轉唱片，不是換畫面
        duo["disc"] = (begin, move, end)
        return w

    def mate_lyrics(self, big):
        """歌詞：正在唱的那句在中間。回傳元件；點一句會放大，放大後點一句會跳過去。"""
        duo, m, tall = self.duo, self.mate, self.tall
        count, height = ((7, 208) if tall else (5, 184)) if big else ((3, 136) if tall else (5, 136))
        rows, state = [], {"line": None, "words": None}
        w = box(gap=0, valign=Gtk.Align.CENTER, vexpand=True)

        def tap(i):
            index = (state["line"] or 0) + i - count // 2
            if not big:
                self.mate_words(True)
            elif 0 <= index < len(m.words):
                self.mate_seek(m.words[index][0])
        for i in range(count):
            b = button("", lambda i=i: tap(i), "lyric")
            line = label("", xalign=0, ellipsize=Pango.EllipsizeMode.END)
            b.set_child(line)
            b.set_size_request(-1, height)
            far = abs(i - count // 2)
            css(b, "sung" if far == 0 else "near" if far == 1 else "far")
            rows.append(line)
            w.append(b)

        def beat():
            at = m.position(time.monotonic())
            now = mate.line_at(m.words, at)
            after = m.words[now + 1][0] - at if now + 1 < len(m.words) else 9
            if after < 1 and state.get("due") != now and m.media and m.media["playing"]:     # 下一句就在這一秒內：準時換，不等下一次更新
                state["due"] = now
                GLib.timeout_add(max(1, math.ceil(after * 1000) + 10), lambda: (state.update(due=None), self.duo is duo and w.get_root() and beat(), False)[2])
            if (state["line"], state["words"]) == (now, m.words):
                return
            if state["line"] is not None and now == state["line"] + 1 and self.motion:    # 換句時往上滑一格
                duo["lyric"] ^= 1
                css(w, "lyric-a", bool(duo["lyric"]))
                css(w, "lyric-b", not duo["lyric"])
            state.update(line=now, words=m.words)
            for i, line in enumerate(rows):
                index = now + i - count // 2
                middle = i == count // 2
                set_text(line, m.words[index][1] if 0 <= index < len(m.words) else "", (120 if tall else 152) if big and middle else 84 if middle else 80 if big else 56)
        duo["beat"].append(beat)
        return w

    def mate_words(self, big):
        self.duo["big"] = big
        self.mate_show("enter-wake")

    def mate_look_up(self):
        """換歌時查歌詞。只有使用者打開開關才會上網查。"""
        song = self.mate.want_words()
        if not song:
            return
        on = core.read_line(mate.LYRICS_FILE) == "on"
        self.mate.words, self.mate.words_for = [], song if on else None
        if self.duo.get("song") != song:
            self.duo["song"] = song
            self.duo["finding"] = on
            if on:
                def done(words):
                    if self.mate.words_for == song:
                        self.mate.words = words
                        if self.duo:
                            self.duo["finding"] = False
                            if self.duo["face"] == "music":
                                self.mate_show()
                self.background(lambda: mate.find_lyrics(*song), done)
            if self.duo["face"] == "music":
                self.mate_show()

    def mate_allow_words(self):
        core.write_line(mate.LYRICS_FILE, "on")
        self.duo["song"] = None
        self.mate_look_up()

    def mate_keys(self, *items, gap=48):
        """播放的按鈕。items：(圖示, 大小, 動作, 說明, 能不能按)。"""
        row, made = box(False, gap=gap, valign=Gtk.Align.CENTER), {}
        for name, size, action, tip, on in items:
            b = sign(name, round(size * .43), action, tip, "round", *(["play"] if name == "play" else []), thick=1.5)
            b.set_size_request(size, size)
            b.set_sensitive(on)
            made[name] = b
            row.append(b)
        state = {}

        def beat():
            playing = bool(self.mate.media and self.mate.media["playing"])
            if state.get("playing") != playing:
                state["playing"] = playing
                big = next(x for x in items if x[0] == "play")[1]
                made["play"].set_child(glyph("pause" if playing else "play", round(big * .43)))
                made["play"].set_tooltip_text("暫停" if playing else "播放")
        self.duo["beat"].append(beat)
        return row

    def mate_music(self):
        duo, m, tall = self.duo, self.mate, self.tall
        big = duo["big"] and bool(m.words)
        media = m.media
        title = sized("", 80 if big else 104, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        singer = sized("", 56, "dim", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        names, at, length = box(gap=8, hexpand=True, valign=Gtk.Align.CENTER), sized("", 80, xalign=1), label("", "dim", xalign=1)
        names.append(title)
        names.append(singer)
        head = box(False, gap=48)
        if big:
            head.append(self.mate_cover(208))
        head.append(names)
        if m.words:
            head.append(sign("shrink" if big else "grow", 68, lambda: self.mate_words(not big), "縮小歌詞" if big else "放大歌詞", "round", thick=1.9))
        keys = box(False, gap=48)
        keys.append(self.mate_keys(("previous", 200, lambda: self.mate_order("previous"), "上一首", media["previous"]), ("play", 256, self.mate_toggle, "播放", True),
                                   ("next", 200, lambda: self.mate_order("next"), "下一首", media["next"])))
        times = box(gap=0, hexpand=True, valign=Gtk.Align.CENTER, visible=bool(media["length"]))
        times.append(at)
        times.append(length)
        keys.append(times)
        shown = {}

        def beat():
            x = m.media
            if not x:
                return
            song = (x["title"], x["artist"], x["length"], x["previous"], x["next"])
            if shown.get("song", song) != song:      # 換歌：按鈕和歌詞都可能不同
                shown["song"] = song
                GLib.idle_add(lambda: (self.duo is duo and duo["face"] == "music" and self.mate_show(), False)[1])
                return
            shown["song"] = song
            set_text(title, x["title"], 80 if big else 104)
            set_text(singer, x["artist"] or x["album"], 56)
            set_text(at, mate.clock_text(m.position(time.monotonic())), 80)
            length.set_label("全長 " + mate.clock_text(x["length"]))
        duo["beat"].append(beat)
        if m.words:
            words = self.mate_lyrics(big)
        elif core.read_line(mate.LYRICS_FILE) != "on":
            words = box(gap=24, valign=Gtk.Align.CENTER, vexpand=True)
            words.append(css(button("顯示歌詞", self.mate_allow_words, "small", "raised"), "start"))
            words.get_first_child().set_halign(Gtk.Align.START)
            words.append(label("會把歌名和歌手送到 lrclib.net 查詢", "dim", xalign=0, wrap=True))
        else:
            words = label("正在找歌詞…" if duo.get("finding") else "這首沒有找到歌詞", "dim", xalign=0, vexpand=True)
        side = box(gap=48, hexpand=True, vexpand=True)
        if big and not tall:       # 歌名和按鈕排成一列，歌詞才放得下五句
            line = box(False, gap=96)
            line.append(head)
            head.set_hexpand(True)
            keys.set_hexpand(False)
            line.append(keys)
            order = (words, line)
        else:
            order = (words, head, keys) if big else (head, words, keys)
        for x in order:
            side.append(x)
        if big:
            side.set_margin_start(SIDE_GAP)
            side.set_margin_end(SIDE_GAP)
            return side
        w = box(tall, gap=40 if tall else 112, margin_start=SIDE_GAP, margin_end=SIDE_GAP)
        w.append(self.mate_disc())
        w.append(side)
        return w

    def mate_video(self):
        duo, m, tall, media = self.duo, self.mate, self.tall, self.mate.media
        w, top = box(gap=0, margin_start=SIDE_GAP, margin_end=SIDE_GAP), box(tall, gap=96)
        texture = self.mate_texture()
        # 圖片疊在固定大小的底上，原圖再大也不會把版面撐開
        still = css(Gtk.Overlay(child=box(), overflow=Gtk.Overflow.HIDDEN), "thumbnail")
        still.set_size_request(1600, 900)
        if texture:
            still.add_overlay(Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.COVER))
        still.set_halign(Gtk.Align.START)
        side, names = box(gap=64, hexpand=True), box(gap=24, vexpand=not tall)
        title, site = sized("", 96 if tall else 80, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=2 if tall else 3, ellipsize=Pango.EllipsizeMode.END), label("", "dim", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        names.append(title)
        names.append(site)
        skip, play = (288, 368) if tall else (224, 272)
        jump = lambda by: lambda: self.mate_seek(m.position(time.monotonic()) + by)
        keys = self.mate_keys(("back10", skip, jump(-10), "倒退 10 秒", media["seek"]), ("play", play, self.mate_toggle, "播放", True),
                              ("skip10", skip, jump(10), "快轉 10 秒", media["seek"]), gap=96 if tall else 32)
        keys.set_halign(Gtk.Align.CENTER if tall else Gtk.Align.START)
        side.append(names)
        side.append(keys)
        top.append(still)
        top.append(side)
        line, at, left = box(False, visible=bool(media["length"]), margin_bottom=24), label("", xalign=0, hexpand=True), label("", "dim", valign=Gtk.Align.END)
        line.append(at)
        line.append(left)

        def part():
            return m.position(time.monotonic()) / m.media["length"] if m.media and m.media["length"] else 0

        def paint(cr, a, b):
            draw.rounded(cr, 0, 0, a, b, 40)
            cr.set_source_rgb(*draw.rgb("#262e37"))
            cr.fill()
            cr.save()
            draw.rounded(cr, 0, 0, a, b, 40)
            cr.clip()
            cr.set_source_rgb(*draw.rgb("#4b6480"))
            cr.rectangle(0, 0, a * part(), b)
            cr.fill()
            cr.set_source_rgb(*draw.rgb("#e8ecf0"))
            cr.rectangle(a * part() - 8, 0, 16, b)
            cr.fill()
            cr.restore()
        width = (1824 if tall else 2736) - SIDE_GAP * 2
        bar = css(canvas(width, 128, paint, visible=bool(media["length"])), "still")
        bar.set_can_target(True)
        grab, drag = {}, Gtk.GestureDrag()

        def begin(_, x, y):
            if m.media and m.media["seek"]:
                grab["x"] = x
                move(_, 0, 0)

        def move(_, dx, dy):
            if "x" in grab and m.media:
                duo["grab"] = max(0, min(1, (grab["x"] + dx) / width)) * m.media["length"]
                m.seek(duo["grab"], time.monotonic())
                beat()

        def end(*_):
            to, duo["grab"] = duo["grab"], None
            grab.clear()
            if to is not None:
                self.mate_seek(to)
        for name, f in (("drag-begin", begin), ("drag-update", move), ("drag-end", end)):
            drag.connect(name, f)
        bar.add_controller(drag)
        duo["disc"] = (begin, move, end)
        shown = {"cover": texture is not None, "title": media["title"]}

        def beat():
            x, now = m.media, m.position(time.monotonic())
            if not x:
                return
            if shown != {"cover": self.mate_texture() is not None, "title": x["title"]}:      # 換影片，或縮圖剛收到
                shown.update(cover=self.mate_texture() is not None, title=x["title"])
                GLib.idle_add(lambda: (self.duo is duo and duo["face"] == "video" and self.mate_show(), False)[1])
                return
            set_text(title, x["title"], 96 if tall else 80)
            site.set_label(x["artist"] or x["album"])
            set_text(at, mate.clock_text(now), 128 if duo["grab"] is not None else 88, 1, True)
            left.set_label("還有 " + mate.clock_text(x["length"] - now))
            bar.queue_draw()
        duo["beat"].append(beat)
        for x in (top, box(vexpand=True), line, bar):
            w.append(x)
        return w
