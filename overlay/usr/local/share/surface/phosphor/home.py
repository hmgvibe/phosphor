"""主畫面和菜單。"""
import os
import time

from gi.repository import Gtk, Pango

from . import core
from .widgets import ART, box, button, EDGE, label, set_ink_text, switch, tile


class Home:
    def show_clock(self):
        if self.live:
            now = time.strftime("%H:%M")
            if self.live["clock"].get_label() != now:  # 沒變就不重畫
                t = time.localtime()
                set_ink_text(self.live["clock"], now, 528, .75)   # 縮小行高，日期才會貼近時鐘
                set_ink_text(self.live["date"],
                             f"{t.tm_mon} 月 {t.tm_mday} 日　星期{'一二三四五六日'[t.tm_wday]}", 56)

    # 主畫面：左邊是狀態和時鐘，右邊整面是連線區；其餘功能都在菜單
    def home(self):
        if self.needs_pin():
            self.lock_page()
            return
        self.stop_camera()
        self.up = self.home
        live = {"clock": label("", "clock", xalign=0), "date": label("", "date", xalign=0),
                "message": label("", "state", wrap=True, xalign=0, max_width_chars=20, visible=False)}
        left = box(gap=0, hexpand=True, margin_top=88, margin_bottom=96, margin_start=112 - EDGE, margin_end=88)
        left.set_size_request(2736 - 1000 - (112 - EDGE) - 88, -1)   # 占滿連線區以外的寬度，連線區的內容變長時才不會推動版面

        top = box(False, gap=0, margin_start=EDGE)
        top.set_size_request(-1, 112)   # 和右邊的圓形按鈕一樣高
        logo = Gtk.Picture.new_for_filename(ART + "logo.png")
        logo.set_can_shrink(False)
        logo.set_can_target(False)
        logo.set_valign(Gtk.Align.CENTER)
        top.append(logo)
        top.append(box(hexpand=True))
        for name_id, action in (("camera", self.camera_page), ("wifi", self.wifi_page), ("battery", self.power_popup)):
            chip = button("", action, "chip")
            chip.set_valign(Gtk.Align.CENTER)
            chip.set_child(label("", ellipsize=Pango.EllipsizeMode.END, max_width_chars=26))
            chip.set_visible(name_id == "wifi")
            live[name_id] = chip
            top.append(chip)
        live["camera"].get_child().set_label("鏡頭使用中")   # 主電腦正在拍攝時才出現
        live["camera"].add_css_class("on")
        left.append(top)

        live["notice"] = box(False, halign=Gtk.Align.START, margin_start=EDGE, margin_top=56, visible=False)
        live["notice"].add_css_class("notice")
        left.append(live["notice"])
        left.append(box(vexpand=True))
        left.append(live["date"])
        left.append(live["clock"])

        side, primary = self.connect_side(live)
        page = box(False, gap=0)
        page.append(left)
        page.append(side)

        self.live = live
        self.popup = False
        self.enter("", page)
        self.win.set_child(Gtk.Overlay(child=page))  # 彈窗會疊在上面
        self.win.set_focus(primary)
        self.show_wifi()
        self.show_clock()
        self.show_host()
        self.show_notice()
        self.poll()

    def show_wifi(self):
        chip, off = self.live["wifi"], self.wifi_now == core.WIFI_OFF
        chip.get_child().set_label("Wi-Fi " + self.wifi_now if off else self.wifi_now)
        (chip.add_css_class if off else chip.remove_css_class)("low")

    def say(self, text):
        """連線區的說明，沒有要說的就不占位置。"""
        if not self.live:      # 從「檔案」頁打開瀏覽器時，不在主畫面
            return
        self.live["message"].set_label(text)
        self.live["message"].set_visible(bool(text))

    def settings_page(self):
        self.up = self.settings_page

        grid = Gtk.Grid(column_homogeneous=True, column_spacing=28, row_spacing=28, margin_top=24)
        items = [tile(name, note, action)[0] for name, note, action in (
            ("Wi-Fi", self.wifi_now, self.wifi_page),
            ("主電腦", core.read_line(core.HOST_FILE) or "還沒設定", self.host_page),
            ("瀏覽器", core.browser_state(core.browser_version(), core.read_line(core.BROWSER_STATUS))[1], self.browser_page),
            ("檔案", f"正在{'移動' if self.job.move else '複製'}…" if self.job else "下載、隨身碟、硬碟空間", self.files_page),
            ("鏡頭", core.camera_text(), self.camera_page),
            ("系統檢查與更新", "Phosphor 版本 " + (core.read_line("/etc/phosphor-version") or "?"), self.check_page))]
        for i, b in enumerate(items):
            b.add_css_class("tall")
            grid.attach(b, i % 3, i // 3, 1, 1)
        bars = []
        for text, name, path, changed in (
                ("主電腦一開機就自動亮屏並連線", "自動連線", core.AUTO_FILE, lambda on: None),
                ("換頁、彈窗和按鈕的動畫", "動畫", core.MOTION_FILE, self.set_motion)):
            def flip(on, path=path, changed=changed):
                core.write_line(path, "on" if on else "off")
                changed(on)
            bar = box(False)
            bar.add_css_class("bar")
            bar.append(label(text, "state", xalign=0, hexpand=True))
            bar.append(switch(name, core.read_line(path) != "off", flip))
            bars.append(bar)
        turned, group = core.read_line(core.PORTRAIT_FILE), None
        bar = box(False)
        bar.add_css_class("bar")
        bar.append(label("串流時的方向（實驗）。上下顛倒就換成反向", "state", xalign=0, hexpand=True))
        for text, value in (("橫放", "off"), ("直放", "90"), ("直放反向", "270")):
            b = Gtk.ToggleButton(label=text, focus_on_click=False, active=turned == value or value == "off" and turned not in ("90", "270"))
            b.add_css_class("auto")
            if group:
                b.set_group(group)
            group = group or b
            b.connect("toggled", lambda w, value=value: w.get_active() and core.write_line(core.PORTRAIT_FILE, value))
            bar.append(b)
        bars.insert(1, bar)
        if os.path.exists(core.INSTALLED):
            bars.append(self.vault_bar())
        self.page("菜單", grid, *bars, back=self.home)
        items[0].grab_focus()

    def show_notice(self):
        """更新準備好、完成或失敗時，在主畫面說明。"""
        area = self.live["notice"]
        versions = {k: core.read_line(core.UPDATE_STATE + k) for k in ("ready", "done", "failed")}
        kind, text = core.update_notice(*versions.values(), core.read_line(core.UPDATE_SEEN), core.read_line(core.UPDATE_TRIAL))
        if self.noticed == (area, text):
            return
        self.noticed = (area, text)
        while area.get_first_child():
            area.remove(area.get_first_child())
        area.set_visible(bool(kind))
        if not kind:
            return
        words = label(text, "state", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        area.append(words)
        if kind == "ready":
            area.append(button("重新開機並更新", lambda: self.apply_update(words), "main"))
        elif kind != "trial":   # 確認中不必按任何東西，約 1 分鐘後會換成完成的說明
            def seen():
                core.write_line(core.UPDATE_SEEN, f"{kind} {versions[kind]}")
                self.show_notice()
            area.append(button("知道了", seen))

    def apply_update(self, words):
        count, _ = core.disk_busy(core.read_line(core.DISK_STATUS))
        if count and time.monotonic() > self.asked:
            self.asked = time.monotonic() + 10
            words.set_label(f"主電腦還開著 {count} 個檔案，再按一次更新")
            return
        words.set_label("正在重新開機…")

        def done(result):
            if not result[0]:
                words.set_label(core.update_text(core.read_line(core.UPDATE_STATUS))[1] or "無法更新，請稍後再試。")
        self.background(lambda: core.run(["systemctl", "--no-ask-password", "start", "surface-update-apply.service"]), done)

    def connect_side(self, live):
        side = box(gap=0)
        side.add_css_class("side")
        side.set_size_request(1000, -1)
        icons = box(False, gap=24, halign=Gtk.Align.END)
        for name, art, action in (("菜單", "settings.png", self.settings_page), ("電源", "power.png", self.power_popup)):
            b = button("", action, "icon")
            b.set_tooltip_text(name)
            picture = Gtk.Picture.new_for_filename(ART + art)
            picture.set_can_shrink(False)
            picture.set_halign(Gtk.Align.CENTER)
            picture.set_valign(Gtk.Align.CENTER)
            b.set_child(picture)
            icons.append(b)
        side.append(icons)
        side.append(box(vexpand=True))
        host = core.read_line(core.HOST_FILE)
        if not host:
            side.append(label("選擇主電腦", "host", xalign=0, margin_bottom=40))
            primary = button("手動輸入", self.host_input, "main", "go")
            side.append(self.finder(3, lambda: primary.remove_css_class("main")))
            side.append(live["message"])
            primary.set_margin_top(56)
            side.append(primary)
            return side, primary
        row = box(False, gap=20)
        live["dot"] = label("●", "dot")
        live["state"] = label("正在確認主電腦…", "state", xalign=0)
        row.append(live["dot"])
        row.append(live["state"])
        side.append(row)
        side.append(label(host, "host", xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=12))
        side.append(live["message"])
        chosen, group = core.read_quality(), None
        thumb, row = box(halign=Gtk.Align.START), box(False, gap=8, homogeneous=True)
        thumb.add_css_class("thumb")
        seg = Gtk.Overlay(child=thumb, margin_top=64)   # 底色在下，按鈕在上
        seg.add_css_class("seg")
        seg.add_overlay(row)
        seg.set_measure_overlay(row, True)
        detail = label("", "detail", margin_top=28, margin_bottom=52)
        turned = "　直放" if core.read_line(core.PORTRAIT_FILE) in ("90", "270") else ""
        for i, (quality, name, note) in enumerate(core.QUALITY):
            note += turned
            b = Gtk.ToggleButton(label=name, focus_on_click=False, active=quality == chosen)
            if group:
                b.set_group(group)
            group = group or b
            if quality == chosen:
                detail.set_label(note)
                thumb.add_css_class(f"at{i}")

            def pick(w, i=i, k=quality, n=note):
                (thumb.add_css_class if w.get_active() else thumb.remove_css_class)(f"at{i}")
                if w.get_active():
                    core.write_line(core.QUALITY_FILE, k)
                    detail.set_label(n)
            b.connect("toggled", pick)
            row.append(b)
        side.append(seg)
        side.append(detail)
        primary = button("連線", lambda: self.session("stream", core.read_quality()), "main", "go")
        side.append(primary)
        return side, primary
