"""共用的畫面元件：按鈕、開關、方塊、按鍵。"""
import ctypes

try:
    ctypes.CDLL("libgtk4-layer-shell.so.0")   # 一定要比 GTK 先載入
except OSError:
    pass
import gi   # noqa: E402
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Graphene, Gtk, Pango

from . import core
try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as Layer
except (ImportError, ValueError):
    Layer = None   # 沒有它只是少了浮在串流上的提示


class CameraView(Gtk.Widget):
    texture, mirror = None, False

    def set_frame(self, texture, mirror):
        self.texture, self.mirror = texture, mirror
        self.queue_draw()

    def do_snapshot(self, snapshot):
        if self.texture:
            core.draw_frame(Graphene, snapshot, self.texture, self.get_width(), self.get_height(), self.mirror)


def box(vertical=True, gap=24, **kw):
    o = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
    return Gtk.Box(orientation=o, spacing=gap, **kw)


def label(text, *css, **kw):
    w = Gtk.Label(label=text, **kw)
    for c in css:
        w.add_css_class(c)
    return w


def button(text, action, *css):
    # 不搶焦點，按虛擬鍵盤時輸入框才不會跳掉
    b = Gtk.Button(label=text, focus_on_click=False)
    for c in css:
        b.add_css_class(c)
    b.connect("clicked", lambda *_: action())
    return b


def switch(text, on, changed):
    """有文字的開關。changed(是否開啟)。"""
    b = Gtk.ToggleButton(focus_on_click=False, valign=Gtk.Align.CENTER, active=on)
    b.add_css_class("auto")
    line, track, knob = box(False, gap=20), box(valign=Gtk.Align.CENTER), box(halign=Gtk.Align.START)
    track.add_css_class("track")
    knob.add_css_class("knob")
    track.append(knob)
    line.append(label(text))
    line.append(track)
    b.set_child(line)
    b.connect("toggled", lambda w: changed(w.get_active()))
    return b


def choice(name, note, action, *css):
    """一整列的選項：左邊名稱，右邊說明。"""
    b = button("", action, "option", *css)
    line = box(False)
    line.append(label(name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
    line.append(label(note, "note"))
    b.set_child(line)
    return b


def tile(name, note, action, *css):
    """兩行的方塊：上面名稱，下面目前狀態。回傳 (按鈕, 狀態文字)。"""
    b = button("", action, "tile", *css)
    inner = box(gap=8, valign=Gtk.Align.CENTER)
    inner.append(label(name, "name", xalign=0))
    state = label(note, "note", xalign=0, ellipsize=Pango.EllipsizeMode.END)
    inner.append(state)
    b.set_child(inner)
    return b, state


def key(text, action, *css, repeat=False, on_release=False):
    """鍵盤按鍵。一碰到就輸入，不等放開，打快時才不會漏字；會換頁的按鍵才等放開。"""
    w = label(text, "key", *css, hexpand=True)
    timer = [0]

    def again():
        action()
        timer[0] = GLib.timeout_add(60, again)
        return False

    def down(*_):
        w.add_css_class("down")
        if not on_release:
            action()
        if repeat and not timer[0]:
            timer[0] = GLib.timeout_add(450, again)

    def up(*_):
        w.remove_css_class("down")
        if timer[0]:
            GLib.source_remove(timer[0])
            timer[0] = 0

    def end(*_):
        pressed = w.has_css_class("down")
        up()
        if on_release and pressed:
            action()
    touch = Gtk.GestureDrag()   # 按下就有反應，而且可以同時按好幾個鍵
    touch.connect("drag-begin", down)
    touch.connect("cancel", up)
    touch.connect("drag-end", end)
    w.connect("unmap", up)
    w.add_controller(touch)
    return w

ART = "/usr/local/share/surface/"  # logo.png 和圖示，由 tools/make-splash.py 產生

EDGE = 64  # 主畫面左側預留的空間，讓大字能往左移，抵銷字型本身的留白


def set_ink_text(w, text, px, line=1):
    """設定文字，並讓筆畫（不是字框）的左緣對齊。字級用屬性設定，這樣不必等樣式載入就能量。"""
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_size_new_absolute(px * Pango.SCALE))
    if line != 1:
        attrs.insert(Pango.attr_line_height_new(line))
    w.set_attributes(attrs)
    w.set_label(text)
    ink, _ = w.get_layout().get_pixel_extents()
    w.set_margin_start(max(0, EDGE - ink.x))
