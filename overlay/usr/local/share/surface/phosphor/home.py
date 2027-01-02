"""主畫面和菜單。"""
import os
import time

from gi.repository import Gtk, Pango

from . import core
from .widgets import art, box, button, EDGE, grid, icon, label, segments, set_ink_text, switch, tile


class Home:
    def show_clock(self):
        if self.live:
            now = time.strftime("%H:%M")
            if self.live["clock"].get_label() != now:  # 沒變就不重畫
                t = time.localtime()
                set_ink_text(self.live["clock"], now, 528, .75)   # 縮小行高，日期才會貼近時鐘
                set_ink_text(self.live["date"],
                             f"{t.tm_mon} 月 {t.tm_mday} 日　星期{'一二三四五六日'[t.tm_wday]}", 56)

    # 主畫面：左邊是狀態和時鐘，右邊的面板是連線；其餘功能都在菜單。直放時面板在下方，圓形按鈕移到最上面
    def home(self):
        if self.needs_pin():
            self.lock_page()
            return
        self.stop_camera()
        if self.mated or self.pairing_page:
            self.mate_leave()
        self.up = self.home
        live = {"clock": label("", "clock", xalign=0), "date": label("", "date", xalign=0),
                "message": label("", "state", wrap=True, xalign=0, max_width_chars=20, visible=False)}
        left = box(gap=0)
        top = box(False, gap=0, margin_start=EDGE)
        top.set_size_request(-1, 112)   # 和圓形按鈕一樣高
        top.append(art("logo"))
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

        side, info, foot, fit = self.panel()
        info.set_vexpand(True)      # 說明緊接在動作上面
        info.set_valign(Gtk.Align.END)
        foot.set_vexpand(False)
        icons = box(False, gap=24, halign=Gtk.Align.END)
        icons.append(icon("settings", "菜單", self.settings_page))
        icons.append(icon("power", "電源", self.power_popup))

        def place(tall):
            if icons.get_parent():
                icons.get_parent().remove(icons)
            icons.set_margin_start(24 if tall else 0)
            top.append(icons) if tall else side.prepend(icons)
        primary, describe = self.connect_side(live, info, foot)
        whole, shape = self.frame(left, side, EDGE, 96)

        self.live = live
        self.popup = False
        self.enter("", whole)
        self.root(Gtk.Overlay(child=whole), fit, place, describe, shape)  # 彈窗會疊在上面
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
        tiles = [tile(name, note, action, "tall", picture=picture)[0] for name, note, action, picture in (
            ("Wi-Fi", self.wifi_now, self.wifi_page, "wifi"),
            ("主電腦", core.read_line(core.HOST_FILE) or "還沒設定", self.host_page, "host"),
            ("瀏覽器", core.browser_state(core.browser_version(), core.read_line(core.BROWSER_STATUS))[1], self.browser_page, "browser"),
            ("檔案", f"正在{'移動' if self.job.move else '複製'}…" if self.job else "下載、隨身碟、硬碟空間", self.files_page, "folder"),
            ("鏡頭", core.camera_text(), self.camera_page, "camera"),
            ("系統檢查與更新", "Phosphor 版本 " + (core.read_line("/etc/phosphor-version") or "?"), self.check_page, "check"))]

        def keep(path, changed=lambda on: None):
            return lambda on: (core.write_line(path, "on" if on else "off"), changed(on))
        info = [label("快速設定", "head", xalign=0),
                switch("自動連線", "主電腦一開機就亮屏，進入主畫面選的模式", core.read_line(core.AUTO_FILE) != "off", keep(core.AUTO_FILE)),
                switch("介面動畫", "換頁、彈窗和按鈕", core.read_line(core.MOTION_FILE) != "off", keep(core.MOTION_FILE, self.set_motion))]
        ways = [("off", "橫放"), ("90", "直放"), ("270", "直放反向")]
        now = core.direction()
        if now == "auto" or core.tilt_sensor():      # 感應器不一定會出現，沒有就不提供
            ways.append(("auto", "自動"))
        seg, _ = segments([text for _, text in ways], [value for value, _ in ways].index(now), lambda i: self.set_direction(ways[i][0]))
        foot = [label("螢幕方向", "head", xalign=0), seg]
        if os.path.exists(core.INSTALLED):
            lock, go = self.vault_controls()
            info += lock
            foot += go
        self.page("菜單", grid(*tiles), back=self.home, side=info, foot=foot)
        tiles[0].grab_focus()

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

    def connect_side(self, live, info, foot):
        """面板的內容。回傳 (主要按鈕, 轉向時要更新的說明)。"""
        host = core.read_line(core.HOST_FILE)
        if not host:
            primary = button("手動輸入", self.host_input, "main", "go")
            info.append(label("選擇主電腦", "host", xalign=0, margin_bottom=24))
            info.append(self.finder(3, 1, lambda: primary.remove_css_class("main")))
            info.append(live["message"])
            foot.append(primary)
            return primary, lambda tall: None
        chosen = core.companion()
        row = box(False, gap=20)
        live["dot"] = label("●", "dot")
        live["state"] = label("正在確認主電腦…", "state", xalign=0)
        row.append(live["dot"])
        row.append(live["state"])
        for w in (row, label(host, "host", xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=12), live["message"]):
            info.append(w)
        detail = label("", "detail", margin_bottom=24, ellipsize=Pango.EllipsizeMode.END)   # 再長也不能撐開面板
        stream, mate = box(gap=28), box(gap=12, valign=Gtk.Align.CENTER, can_target=False)
        for text in ("時鐘、遊戲、媒體，跟著主電腦切換", "只傳資料，幾乎不占 Wi-Fi" if self.peer.known() else "還沒配對連接助手，進去後可以配對"):
            mate.append(label(text, "detail", ellipsize=Pango.EllipsizeMode.END))

        def switched(on):
            """畫質和陪伴模式的說明疊在同一個位置，只換顯示哪一個，切換時版面不會動。"""
            stream.set_sensitive(not on)
            for w, hidden in ((stream, on), (mate, not on)):
                (w.add_css_class if hidden else w.remove_css_class)("away")

        def switch_to(i):
            core.write_line(core.MODE_FILE, ("stream", "companion")[i])
            switched(bool(i))
        modes, _ = segments(["延伸螢幕", "陪伴"], int(chosen), switch_to)
        modes.set_margin_top(32)
        info.append(modes)
        keys = [k for k, _, _ in core.QUALITY]

        def describe(*_):
            detail.set_label(core.quality_note(core.read_quality(), self.tall))
        seg, _ = segments([name for _, name, _ in core.QUALITY], keys.index(core.read_quality()),
                          lambda i: (core.write_line(core.QUALITY_FILE, keys[i]), describe()))
        stream.append(seg)
        stream.append(detail)
        place = Gtk.Overlay(child=stream)
        place.add_overlay(mate)
        for w in (stream, mate):
            w.add_css_class("swap")
        switched(chosen)
        primary = button("連線", lambda: self.mate_page() if core.companion() else self.session("stream", core.read_quality()), "main", "go")
        foot.append(place)
        foot.append(primary)
        return primary, describe
