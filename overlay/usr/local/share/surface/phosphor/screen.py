"""螢幕方向：手動選擇，或跟著方向感應器。整個畫面都由 Sway 轉向，觸控、瀏覽器和串流也會跟著轉。"""

from gi.repository import Gdk

from . import core


class Screen:
    def watch_screen(self):
        """記住螢幕，轉向之後重新排版。"""
        self.screen = Gdk.Display.get_default().get_monitors().get_item(0)
        if self.screen:
            self.screen.connect("notify::geometry", lambda *_: self.reshape())
            self.reshape()

    def reshape(self):
        g = self.screen.get_geometry()
        self.set_tall(g.height > g.width)

    def set_tall(self, tall):
        if tall == self.tall:
            return
        self.tall = tall
        (self.win.add_css_class if tall else self.win.remove_css_class)("tall")
        for shape in self.shapes:
            shape(tall)

    def set_direction(self, value):
        core.write_line(core.PORTRAIT_FILE, value)
        self.tilt = None
        if value != "auto":
            self.turn({"off": "normal"}.get(value, value))

    def turn(self, way):
        self.background(lambda: core.run(["surface-rotate", way], timeout=10), lambda _: None)

    def follow(self):
        """自動：每秒看一次感應器，連續兩次一樣才轉。串流的解析度在連線時就決定了，所以串流中不轉。"""
        if core.direction() != "auto" or self.tilting or self.installing or self.auto.blank or self.mode() == "stream":
            return
        self.tilting = True

        def done(way):
            self.tilting = False
            if way and way == self.tilt and way != (core.read_line(core.TURN_FILE) or "normal"):
                self.turn(way)
            self.tilt = way
        self.background(core.read_tilt, done)
