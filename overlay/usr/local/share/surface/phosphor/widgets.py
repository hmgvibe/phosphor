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
    texture, mirror, turn = None, False, 0

    def set_frame(self, texture, mirror, turn=0):
        self.texture, self.mirror, self.turn = texture, mirror, turn
        self.queue_draw()

    def do_snapshot(self, snapshot):
        if self.texture:
            core.draw_frame(Graphene, snapshot, self.texture, self.get_width(), self.get_height(), self.mirror, self.turn)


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


ART = "/usr/local/share/surface/"  # logo.png 和圖示，由 tools/make-splash.py 產生
PAGE, SIDE = 1544, 960   # 內容和右邊面板的寬度，加上邊距剛好是螢幕的 2736。直放時內容一樣寬，面板移到下方


def art(name):
    """圖示（54 x 54）或 logo，不縮放。Gtk.Picture 會依分到的寬度要求等比的高度，所以圖示用 Gtk.Image，卡片才不會被撐高。"""
    if name == "logo":
        w = Gtk.Picture.new_for_filename(ART + name + ".png")
        w.set_can_shrink(False)
        w.set_halign(Gtk.Align.START)      # 分到的寬度比圖大，靠左才會對齊時鐘
    else:
        w = Gtk.Image.new_from_file(ART + name + ".png")
        w.set_pixel_size(54)
        w.set_halign(Gtk.Align.CENTER)
    w.set_can_target(False)
    w.set_valign(Gtk.Align.CENTER)
    return w


def icon(name, tip, action):
    """圓形的圖示按鈕。"""
    b = button("", action, "icon")
    b.set_tooltip_text(tip)
    b.set_valign(Gtk.Align.CENTER)
    b.set_child(art(name))
    return b


def grid(*items, columns=2):
    """排成等寬的幾欄。"""
    g = Gtk.Grid(column_homogeneous=True, column_spacing=28, row_spacing=28)
    for i, w in enumerate(items):
        g.attach(w, i % columns, i // columns, 1, 1)
    if 0 < len(items) < columns:       # 占住空的格子，只有一項時才不會拉滿整排
        g.attach(box(), columns - 1, 0, 1, 1)
    return g


def pair(*items):
    """並排、等寬的按鈕。"""
    row = box(False, homogeneous=True)
    for w in items:
        row.append(w)
    return row


def words(name, note="", wrap=False):
    """兩行文字：名稱和說明。回傳 (元件, 名稱, 說明)。"""
    lines = box(gap=4, valign=Gtk.Align.CENTER, hexpand=True)
    cut = {"wrap": True} if wrap else {"ellipsize": Pango.EllipsizeMode.END}
    top, below = label(name, "name", xalign=0, **cut), label(note, "note", xalign=0, visible=bool(note), **cut)
    lines.append(top)
    lines.append(below)
    return lines, top, below


def card(name, note="", *dot):
    """只顯示的卡片。dot：名稱前面的燈號，例如 "on"、"bad"，空字串是灰色。"""
    w = box(False, gap=28)
    w.add_css_class("card")
    if dot:
        w.append(label("●", "dot", *filter(None, dot)))
    w.append(words(name, note)[0])
    return w


def fact(name, value):
    """上面是小字的項目名稱，下面是內容。回傳 (卡片, 內容文字)。"""
    w = box(gap=4)
    w.add_css_class("card")
    w.add_css_class("fact")
    shown = label(value, "name", xalign=0, wrap=True)
    w.append(label(name, "note", xalign=0))
    w.append(shown)
    return w, shown


def tile(name, note, action, *css, picture=""):
    """可以按的卡片：名稱和目前狀態。回傳 (按鈕, 狀態文字)。"""
    b = button("", action, "tile", *css)
    tall = "tall" in css
    inner = box(tall, gap=36)
    if picture:
        badge = box(halign=Gtk.Align.START, valign=Gtk.Align.CENTER, vexpand=False)
        badge.add_css_class("badge")
        mark = art(picture)
        mark.set_vexpand(True)
        badge.append(mark)
        inner.append(badge)
        if tall:
            inner.append(box(vexpand=True))
    lines, _, state = words(name, note)
    inner.append(lines)
    b.set_child(inner)
    return b, state


def choice(name, note, action, *css):
    """搜尋到的選項，出現時會往上浮。"""
    return tile(name, note, action, "option", *css)[0]


def switch(text, note, on, changed):
    """面板裡的一列開關。changed(是否開啟)。"""
    b = Gtk.ToggleButton(focus_on_click=False, active=on)
    b.add_css_class("setting")
    line = box(False, gap=28)
    line.append(words(text, note)[0])
    line.append(track())
    b.set_child(line)
    b.connect("toggled", lambda w: changed(w.get_active()))
    return b


def track():
    line, knob = box(valign=Gtk.Align.CENTER), box(halign=Gtk.Align.START)
    line.add_css_class("track")
    knob.add_css_class("knob")
    line.append(knob)
    return line


def confirm(text, changed):
    """要勾選才能繼續的項目。"""
    b = Gtk.ToggleButton(focus_on_click=False)
    b.add_css_class("confirm")
    line = box(False, gap=32)
    mark = label("✓", "tick", valign=Gtk.Align.CENTER)
    line.append(mark)
    line.append(label(text, xalign=0, hexpand=True, wrap=True))
    b.set_child(line)
    b.connect("toggled", lambda w: changed())
    return b


def segments(options, chosen, changed):
    """左右滑動的單選。options 是文字，changed(第幾個)。寬度固定是面板裡的寬度，寫在 style.css。回傳 (元件, 按鈕清單)。"""
    thumb, row = box(halign=Gtk.Align.START), box(False, gap=8, homogeneous=True)
    thumb.add_css_class("thumb")
    thumb.add_css_class(f"of{len(options)}")
    thumb.add_css_class(f"at{chosen}")
    seg = Gtk.Overlay(child=thumb)   # 底色在下，按鈕在上
    seg.add_css_class("seg")
    seg.add_overlay(row)
    seg.set_measure_overlay(row, True)
    buttons = []
    for i, text in enumerate(options):
        b = Gtk.ToggleButton(label=text, focus_on_click=False, active=i == chosen)
        if buttons:
            b.set_group(buttons[0])

        def pick(w, i=i):
            (thumb.add_css_class if w.get_active() else thumb.remove_css_class)(f"at{i}")
            if w.get_active():
                changed(i)
        b.connect("toggled", pick)
        buttons.append(b)
        row.append(b)
    return seg, buttons


def key(text, action, *css, repeat=False, on_release=False):
    """鍵盤按鍵。一碰到就輸入，不等放開，打快時才不會漏字；會換頁的按鍵才等放開。"""
    return press(label(text, "key", *css, hexpand=True), action, repeat, on_release)


def press(w, action, repeat=False, on_release=False):
    """讓 w 一碰到就執行 action。repeat：按住時連續執行。"""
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

EDGE = 64  # 主畫面左側預留的空間，讓大字能往左移，抵銷字型本身的留白


BASE = {}


def set_text(w, text, px, line=1, thin=False):
    """設定文字和字級。line 是行高的倍數；0 是讓文字框的下緣剛好在基線上，大小不同的字才能對齊。
    thin 是細體，數字每個一樣寬，每秒更新時才不會左右晃；這套字型同樣字級比較小，所以放大到一樣高。"""
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_size_new_absolute(round(px * (1.128 if thin else 1) * Pango.SCALE)))
    if thin:       # 中日韓字型套件沒有細體；這一套的數字和它是同一個設計
        attrs.insert(Pango.attr_family_new("Source Sans 3"))
        attrs.insert(Pango.attr_weight_new(Pango.Weight.LIGHT))
        attrs.insert(Pango.attr_font_features_new("tnum"))
        attrs.insert(Pango.attr_letter_spacing_new(int(-px * .03) * Pango.SCALE))
    if line == 0:          # 兩種字型的上下留白不同，所以量一次；上方補到一樣高（字級的 .872 倍）
        if thin not in BASE:
            layout = w.create_pango_layout("0")
            layout.set_attributes(attrs)
            high = layout.get_size()[1]
            under = high - layout.get_baseline()
            BASE[thin] = 1 - 2 * under / high, max(0, .872 - (high - 2 * under) / Pango.SCALE / px)
        line, lack = BASE[thin]
        w.set_margin_top(round(lack * px))
    if line != 1:
        attrs.insert(Pango.attr_line_height_new(line))
    w.set_attributes(attrs)
    w.set_label(text)


def set_ink_text(w, text, px, line=1, thin=False):
    """設定文字，並讓筆畫（不是字框）的左緣對齊。字級用屬性設定，這樣不必等樣式載入就能量。"""
    set_text(w, text, px, line, thin)
    ink, _ = w.get_layout().get_pixel_extents()
    w.set_margin_start(max(0, EDGE - ink.x))
