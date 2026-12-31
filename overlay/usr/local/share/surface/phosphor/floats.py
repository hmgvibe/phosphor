"""浮在所有畫面（包括串流）上的提示：電量和亮度。"""

from gi.repository import GLib, Gtk

from . import core
from .widgets import box, button, label, Layer


class Floats:
    # 浮在所有畫面（包括全螢幕串流）上的提示，不搶鍵盤，旁邊照常可以觸控
    def float_on(self, name, content, seconds, bottom=False):
        """顯示提示；seconds 是幾秒後收起，0 是一直留著。"""
        self.float_off(name)
        if not Layer or not Layer.is_supported():
            return
        if bottom:
            content.add_css_class("low")
        w = Gtk.Window(application=self, child=content)
        w.add_css_class("float")
        Layer.init_for_window(w)
        Layer.set_namespace(w, "phosphor-" + name)
        Layer.set_layer(w, Layer.Layer.OVERLAY)
        Layer.set_keyboard_mode(w, Layer.KeyboardMode.NONE)
        edge = Layer.Edge.BOTTOM if bottom else Layer.Edge.TOP
        Layer.set_anchor(w, edge, True)
        Layer.set_margin(w, edge, 56)
        self.floats[name] = w
        w.present()
        if seconds:
            GLib.timeout_add(int(seconds * 1000), lambda: self.floats.get(name) is w and self.float_off(name))

    def float_off(self, name):
        w = self.floats.pop(name, None)
        if w:
            w.destroy()
        return False

    def check_battery(self):
        def done(battery):
            if core.battery_empty(battery) and not self.installing:
                self.empty += 1
                if self.empty == 2:   # 連續兩次才算，避免電池偶爾回報錯誤
                    self.last_call(battery[0])
                if self.empty >= 2:
                    return
            elif self.empty:
                self.empty = 0
                self.float_off("battery")
            if self.auto.blank:   # 熄屏時看不到，等喚醒再提醒
                return
            level = self.alert.step(battery)
            if level == "hide":
                self.float_off("battery")
            elif level is not None:
                urgent = level <= 10
                row = box(False, gap=36)
                row.add_css_class("toast")
                if urgent:
                    row.add_css_class("urgent")
                row.append(label(f"電量只剩 {level}%，請馬上接上電源" if urgent else f"電量剩 {level}%，請接上電源"))
                row.append(button("知道了", lambda: self.float_off("battery")))
                self.float_on("battery", row, 0 if urgent else 12)
        self.background(core.read_battery, done)

    def last_call(self, level):
        """快沒電了：說明後正常關機，資料碟才來得及寫完。期間接上電源就取消。熄屏時也會關機。"""
        row = box()
        row.add_css_class("toast")
        row.add_css_class("urgent")
        row.append(label(f"電量只剩 {level}%，{core.SHUTDOWN_WAIT} 秒後自動關機。接上電源可取消"))
        self.float_on("battery", row, 0)

        def off(battery):
            self.empty = 0   # 關機失敗的話，之後會再試
            if core.battery_empty(battery):
                self.background(lambda: core.run(["systemctl", "poweroff"]), lambda _: None)
            else:
                self.float_off("battery")
        GLib.timeout_add(core.SHUTDOWN_WAIT * 1000, lambda: (self.background(core.read_battery, off), False)[1])

    def show_brightness(self):
        """音量鍵調過亮度，或瀏覽器開著時調過音量。"""
        sound = self.mode() == "browser" and self.kind == "browser"
        volume = core.read_line(core.VOLUME_FILE)
        level = (int(volume) if volume.isdigit() else None) if sound else core.brightness_percent(core.read_line(core.BRIGHTNESS_FILE))
        if level is None or self.auto.blank:
            return
        if "brightness" not in self.floats or self.osd["sound"] != sound:
            row = box(False, gap=32)
            row.add_css_class("toast")
            bar, words = Gtk.ProgressBar(valign=Gtk.Align.CENTER), label("", width_chars=5, xalign=1)
            for w in (label("音量" if sound else "亮度"), bar, words):
                row.append(w)
            self.osd = {"bar": bar, "words": words, "turn": 0, "sound": sound}
            self.float_on("brightness", row, 0, bottom=True)
        osd = self.osd
        osd["bar"].set_fraction(min(1, level / 100))
        osd["words"].set_label(f"{level}%")
        osd["turn"] += 1   # 連續調整時重新計時，停下來 1.5 秒後才收起
        turn = osd["turn"]
        GLib.timeout_add(1500, lambda: self.osd is osd and osd["turn"] == turn and self.float_off("brightness"))
