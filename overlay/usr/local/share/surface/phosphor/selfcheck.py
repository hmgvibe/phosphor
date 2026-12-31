"""自我檢查：虛擬機測不到的鏡頭和觸控，在真正的 Surface 上確認。"""
import json
import math
import os
import threading
import time

from gi.repository import GLib, Gtk

from . import core
from .widgets import box, button, label

SPOT, MARGIN = 160, 80      # 圓圈的大小和離邊緣的距離


class SelfCheck:
    def selfcheck_page(self):
        area = box(gap=20, margin_top=24)
        note = label("正在檢查鏡頭…", "state", wrap=True, xalign=0)
        go = button("開始檢查觸控", lambda: self.touch_page(items), "main", "go")
        go.set_visible(False)
        self.page("自我檢查", note, area, go, back=self.check_page)
        token = self.checking = object()    # 離開這一頁時 stop_camera 會清掉，背景的拍攝就停止
        items = []

        def done(result):
            if self.checking is not token:
                return
            items.extend(result)
            for ok, name, text in items:
                area.append(self.result_row(ok, name, text))
            note.set_label("接下來依序點五個圓圈的中心，確認觸控位置。")
            go.set_visible(True)
            go.grab_focus()
        self.background(lambda: self.try_cameras(lambda: self.checking is token), done)

    def result_row(self, ok, name, text):
        card = box(False, gap=28)
        card.add_css_class("item")
        card.append(label("●", "dot", "on" if ok else "bad"))
        card.append(label(name, "name", xalign=0, hexpand=True))
        card.append(label(text, "note"))
        return card

    def try_cameras(self, wanted):
        """在背景執行：前後鏡頭各拍一段，看最後一張有沒有內容。影像不會儲存。"""
        names = (("CAMF", "前鏡頭"), ("CAMR", "後鏡頭"))
        if os.path.exists(core.CAMERA_LIVE):
            return [(True, "鏡頭", "主電腦正在使用，略過")]
        if not os.path.exists(core.CAMERA_FIRMWARE):
            return [(True, "鏡頭", "還沒用過，略過。先打開一次「鏡頭」就能檢查")]
        ok, out = core.run(["systemctl", "--no-ask-password", "start", "surface-camera.service"], timeout=240)
        if not ok:
            return [(False, "鏡頭", "驅動沒有載入")]
        try:
            import gi
            gi.require_version("Gst", "1.0")
            from gi.repository import Gst
            Gst.init(None)
            found = core.camera_names(Gst)
        except (ImportError, ValueError, GLib.Error) as e:
            return [(False, "鏡頭", f"無法使用影像元件：{e}"[:60])]
        results = []
        for code, title in names:
            name = next((n for n in found if code in n), None)
            results.append((False, title, "找不到") if not name else self.try_camera(Gst, name, title, wanted))
        return results

    def try_camera(self, Gst, name, title, wanted):
        got, enough = [0, None], threading.Event()

        def frame(*image):
            got[0] += 1
            got[1] = image
            if got[0] >= 20:     # 前幾張還在調整曝光
                enough.set()
        source = Gst.ElementFactory.make("libcamerasrc")
        source.set_property("camera-name", name)
        pipeline = core.camera_pipeline(Gst, source, core.CAMERA_SIZES[0], frame)
        pipeline.set_state(Gst.State.PLAYING)
        end = time.monotonic() + 12
        while wanted() and time.monotonic() < end and not enough.wait(.2):
            pass
        pipeline.set_state(Gst.State.NULL)
        if not got[1]:
            return False, title, "沒有畫面"
        w, h, data = got[1]
        problem = core.frame_problem(data, w, h)
        return not problem, title, problem or f"{w} × {h}"

    def touch_page(self, items):
        """整個畫面依序出現五個圓圈。用手指點中心，量出偏了多少。"""
        self.live = None
        self.stop_camera()
        start, center, end = Gtk.Align.START, Gtk.Align.CENTER, Gtk.Align.END
        places = [(start, start), (end, start), (end, end), (start, end), (center, center)]
        offsets, spots = [], []
        screen = Gtk.Overlay(child=box())
        words = box(gap=40, halign=center, valign=start, margin_top=280)
        text = label("", "title")
        words.append(text)
        words.append(button("這裡點不到，略過", lambda: hit(None), "back"))
        for across, down in places:
            spot = box(halign=across, valign=down, margin_start=MARGIN, margin_end=MARGIN, margin_top=MARGIN, margin_bottom=MARGIN)
            spot.add_css_class("spot")
            spot.set_size_request(SPOT, SPOT)
            spot.set_can_target(False)
            spots.append(spot)
            screen.add_overlay(spot)
        screen.add_overlay(words)

        def show():
            for i, spot in enumerate(spots):
                spot.set_visible(i == len(offsets))
            text.set_label(f"點圓圈的中心（{len(offsets) + 1} / {len(places)}）")

        def hit(distance):
            offsets.append(distance)
            if len(offsets) == len(places):
                self.finish_selfcheck(items, offsets)
            else:
                show()

        def pressed(_, _n, x, y):
            if len(offsets) == len(places):
                return
            w, h = screen.get_width(), screen.get_height()
            far = MARGIN + SPOT / 2
            across, down = places[len(offsets)]
            cx = {start: far, center: w / 2, end: w - far}[across]
            cy = {start: far, center: h / 2, end: h - far}[down]
            distance = math.hypot(x - cx, y - cy)
            if distance < 400:      # 太遠的是誤觸，不算
                hit(distance)
        tap = Gtk.GestureClick()
        tap.connect("pressed", pressed)
        screen.add_controller(tap)
        show()
        self.enter("觸控", screen)
        self.win.set_child(screen)

    def finish_selfcheck(self, items, offsets):
        problem, note = core.touch_problem(offsets)
        items = [*items, (not problem, "觸控", "　".join(x for x in (problem, note) if x))]
        version = core.read_line("/etc/phosphor-version") or "?"
        core.write_line(core.SELFTEST_FILE, json.dumps(
            {"version": version, "at": time.strftime("%Y-%m-%d %H:%M"), "items": items}, ensure_ascii=False))
        bad = sum(not ok for ok, _, _ in items)
        area = box(gap=20, margin_top=24)
        for ok, name, text in items:
            area.append(self.result_row(ok, name, text))
        again = button("再檢查一次", self.selfcheck_page)
        self.page("自我檢查結果", label(f"{bad} 項有問題，可以到「系統檢查」存下回報。" if bad else "鏡頭和觸控都正常。", "state", xalign=0),
                  area, back=self.check_page, actions=[again])
        again.grab_focus()
