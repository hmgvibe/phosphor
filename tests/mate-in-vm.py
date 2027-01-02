#!/usr/bin/python3
"""在虛擬機裡用真正的 GTK 走過陪伴模式。由 mate-test.sh 帶進去，暫時代替 surface-ui，不會放進映像。

一、用範例資料打開每一頁，橫放和直放都截圖，檢查有沒有超出畫面或被截斷的字。
二、和外面的假主電腦（drive-mate.py）經過防火牆配對、連線，再用假手指滑動、轉唱片和打字。"""
import os
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = ["/usr/local/share/surface", HERE]
os.environ.setdefault("GSK_RENDERER", "cairo")
os.environ.setdefault("GTK_A11Y", "none")

from phosphor.app import App   # noqa: E402  一定要最先，它在 GTK 之前載入浮層元件
from gi.repository import GLib, Gtk   # noqa: E402

import fakeapp   # noqa: E402
from phosphor import companion, core, draw, faces   # noqa: E402

say = lambda *a: print(*a, flush=True)


def walk(w):
    yield w
    kid = w.get_first_child()
    while kid:
        yield from walk(kid)
        kid = kid.get_next_sibling()


def inside(w, kind):
    while w and not isinstance(w, kind):
        w = w.get_parent()
    return w


class Real:
    """讓 fakeapp.py 的範例能用在真正的程式上。"""

    def __init__(self, app):
        self.app, self.win, self.shift = app, self, 0
        companion.time = faces.time = type(sys)("time")
        companion.time.__dict__.update(vars(time), monotonic=lambda: time.monotonic() + self.shift)

    @property
    def clock(self):
        return time.monotonic() + self.shift

    @clock.setter
    def clock(self, value):
        self.shift = value - time.monotonic()

    def hear(self, t, /, **body):
        self.app.mate_heard(t, {"t": t, **body})

    def find(self, test):
        return next((w for w in walk(self.app.win) if w.get_mapped() and test(w)), None)

    def texts(self):
        return [w.get_label() for w in walk(self.app.win) if isinstance(w, Gtk.Label) and w.get_mapped() and w.get_label()]

    def click(self, text):
        w = inside(self.find(lambda w: isinstance(w, Gtk.Label) and w.get_label() == text), Gtk.Button)
        if isinstance(w, Gtk.ToggleButton):
            w.set_active(True)
        else:
            w.emit("clicked")

    def bounds(self, w):
        ok, r = w.compute_bounds(self.app.win)
        return r.get_x(), r.get_y(), r.get_x() + r.get_width(), r.get_y() + r.get_height()

    def fresh(self):
        self.app.stop_camera()       # 先離開目前的畫面，它會存檔
        self.app.mate = self.app.mate_memory = None
        self.shift = 0
        for name in ("companion.json", "lyrics"):
            if os.path.exists(os.path.join(core.CONF, name)):
                os.remove(os.path.join(core.CONF, name))

    def look(self):
        """這一頁的問題。"""
        wide, high = self.app.win.get_width(), self.app.win.get_height()
        wrong = []
        foot = self.bounds(self.app.duo["foot"])
        if abs(foot[3] - (high - 96)) > 1:
            wrong.append(f"切換鍵被推到 {foot[3]:.0f}，應該是 {high - 96}")
        for w in walk(self.app.win):
            if not w.get_mapped() or not isinstance(w, (Gtk.Label, Gtk.Button, Gtk.Entry)) or inside(w, Gtk.ScrolledWindow):
                continue
            x, y, right, bottom = self.bounds(w)
            name = w.get_label() if isinstance(w, Gtk.Label) else w.get_tooltip_text() or type(w).__name__
            if x < -1 or y < -1 or right > wide + 1 or bottom > high + 1:
                wrong.append(f"{name!r} 超出畫面 {x:.0f},{y:.0f}–{right:.0f},{bottom:.0f}")
            if isinstance(w, Gtk.Label) and w.get_layout().is_ellipsized():
                wrong.append(f"{name!r} 被截斷")
        return wrong


def steps(f):
    app = f.app
    say("window=", app.win.get_width(), app.win.get_height())
    say("font=" + subprocess.run(["fc-match", "Source Sans 3:weight=50"], capture_output=True, text=True).stdout.strip())
    say("font_default=" + subprocess.run(["fc-match", "sans:lang=en"], capture_output=True, text=True).stdout.strip())
    names = [n for n in fakeapp.SCENES if n.startswith("陪伴")]
    for tall in (False, True):
        core.write_line(core.PORTRAIT_FILE, "90" if tall else "off")
        subprocess.run(["surface-rotate"])
        for _ in range(20):
            yield .5
            if app.tall == tall and app.win.get_width() == (1824 if tall else 2736):
                break
        for i, name in enumerate(names):
            f.fresh()
            for step in fakeapp.SCENES[name]:
                step(f)
            yield .9
            wrong = f.look()
            say(f"page_{'tall' if tall else 'wide'}_{i}={'ok' if not wrong else 'fail'} {name}", *wrong)
            say(f"SHOT {'tall' if tall else 'wide'}-{i:02}")
            yield 1.5
    core.write_line(core.PORTRAIT_FILE, "off")
    subprocess.run(["surface-rotate"])
    yield 3

    # 轉唱片時的處理器用量：只有封面在動
    f.fresh()
    fakeapp.companion("music")(f)
    yield 1
    before, began = time.process_time(), time.monotonic()
    yield 6
    say(f"music_cpu={(time.process_time() - before) / (time.monotonic() - began):.0%}")
    f.app.set_motion(False)
    app.mate_build()
    yield 1
    before, began = time.process_time(), time.monotonic()
    yield 6
    say(f"music_cpu_still={(time.process_time() - before) / (time.monotonic() - began):.0%}")
    f.app.set_motion(True)

    finger = lambda *xy: open(HERE + "/finger", "a").write(" ".join(str(round(v)) for v in xy) + "\n")
    test = lambda name, good, *more: say(f"{name}={'ok' if good else 'fail'}", *more)
    # 手指：上下開關啟動台，左右換頁，在卡片上左右換卡片
    f.fresh()
    fakeapp.companion()(f)
    yield 1
    finger(900, 1000, 900, 500)
    yield 2
    test("swipe_up", app.duo["open"])
    say("SHOT open")
    yield 1.5
    finger(900, 700, 900, 1250)
    yield 2
    test("swipe_down", not app.duo["open"])
    finger(2400, 1000, 1900, 1000)
    yield 2
    test("swipe_card", (app.duo["card"], app.duo["face"]) == ("timer", "clock"), app.duo["card"], app.duo["face"])
    finger(1900, 1000, 2400, 1000)
    yield 2
    # 打字：碰到輸入欄位時鍵盤出現，欄位不能被擋住；碰別的地方就收起
    entry = f.find(lambda w: isinstance(w, Gtk.Entry))
    x, y, right, bottom = f.bounds(entry)
    finger((x + right) / 2, (y + bottom) / 2)
    yield 4
    shown = app.keyboard and app.keyboard.poll() is None
    x, y, right, bottom = f.bounds(entry)
    test("typing", app.duo["typing"] and shown and bottom < app.win.get_height() - 786, bool(shown), round(bottom))
    say("SHOT typing")
    yield 1.5
    # 打好字按加號：要真的加進去，而且鍵盤留著
    entry.set_text("測試待辦")
    yield .5
    plus = f.find(lambda w: isinstance(w, Gtk.Button) and w.get_tooltip_text() == "加入")
    x, y, right, bottom = f.bounds(plus)
    finger((x + right) / 2, (y + bottom) / 2)
    yield 2
    test("add", app.mate.book.todos[-1][0] == "測試待辦" and app.duo["typing"])
    finger(500, 300)
    yield 2
    test("typing_done", not app.duo["typing"] and abs(f.bounds(app.duo["foot"])[3] - 1728) < 2)
    finger(1200, 500, 600, 500)
    yield 2
    test("swipe_page", app.duo["pick"] == "game", app.duo["pick"])

    # 遊戲筆記：打字時第一行要看得到
    f.fresh()
    fakeapp.companion("game")(f)
    yield 1
    pad = lambda: f.bounds(f.find(lambda w: isinstance(w, Gtk.TextView)))
    x, y, right, bottom = pad()
    finger((x + right) / 2, y + 100)
    yield 4
    x, y, right, bottom = pad()
    test("note_typing", app.duo["typing"] and not app.duo["numbers"].get_visible() and y > 0 and y + 100 < app.win.get_height() - 786, round(y), round(bottom))
    say("SHOT note")
    yield 1.5

    # 從主畫面進入：選「陪伴」再按「連線」，面板的其他東西不能移動
    f.fresh()
    core.write_line(core.HOST_FILE, "192.0.2.1")
    app.home()
    yield 1
    go = lambda: f.bounds(inside(f.find(lambda w: isinstance(w, Gtk.Label) and w.get_label() == "連線"), Gtk.Button))
    before = go()
    say("SHOT home")
    yield 1.5
    f.click("陪伴")
    yield 1
    still = go() == before
    say("SHOT home-companion")
    yield 1.5
    f.click("連線")
    yield 1
    test("entry", still and app.mated and app.duo, before)

    # 和外面的假主電腦配對、連線
    f.fresh()
    app.mate_page()
    app.mate_pair()
    say("PAIR")
    code = None
    for _ in range(40):
        yield .5
        code = next((t for t in f.texts() if re.fullmatch(r"\d{3} \d{3}", t)), None)
        if code:
            break
    say("code=" + str(code))
    say("SHOT pair")
    yield 1.5
    f.click("相同")
    for _ in range(20):
        yield .5
        if "配對完成" in f.texts():
            break
    test("paired", "配對完成" in f.texts())
    f.click("完成")
    yield 1
    for _ in range(40):
        yield .5
        if app.duo and app.mate.online and app.duo["face"] == "music":
            break
    test("link", app.duo and app.mate.online and app.duo["face"] == "music", app.duo and app.duo["face"])
    yield 1
    disc = f.find(lambda w: w.has_css_class("still"))
    x, y, _, _ = f.bounds(disc)
    x, y = x + draw.CENTER[0], y + draw.CENTER[1]
    at = app.mate.position(f.clock)
    began = f.clock
    finger(x + 420, y, x, y + 420)           # 順時針四分之一圈，往後 7.5 秒
    yield 2.5
    moved = app.mate.position(f.clock) - at - (f.clock - began)
    test("turn", 5 < moved < 9, f"{moved:.1f}")
    say("SHOT music")
    yield 1.5
    finger(x, y)
    yield 2
    test("tap", not app.mate.media["playing"])
    app.power_key()
    yield 2
    test("leave", app.live and not app.mated and not app.peer.server)
    say("memory_mb=" + re.search(r"VmRSS:\s+(\d+)", open("/proc/self/status").read()).group(1)[:-3])
    say("MATE-END")


def main():
    app = App()

    def go():
        app.mated = True
        todo = steps(Real(app))

        def on():
            try:
                GLib.timeout_add(int(next(todo) * 1000), on)
            except StopIteration:
                pass
            except Exception:
                import traceback
                say("stopped=" + traceback.format_exc())
                say("MATE-END")
            return False
        on()
        return False
    app.connect_after("activate", lambda *_: GLib.timeout_add(3000, go))
    app.tick = lambda: (app.mate_second(), app.follow(), True)[2]       # 不要自動連線或熄屏
    return app.run([])


if __name__ == "__main__":
    sys.exit(main())
