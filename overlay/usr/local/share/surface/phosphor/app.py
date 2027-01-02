"""程式本身：啟動、換頁和背景工作。"""
import os
import pathlib
import signal
import threading

from .widgets import box, icon, label, PAGE, SIDE   # 一定要最先：它在 GTK 之前載入浮層元件，順序反了就沒有浮在串流上的提示
from gi.repository import GLib, Gdk, Gio, Gtk, Pango

from . import core
from .camera import Camera
from .companion import Companion
from .faces import Faces
from .floats import Floats
from .home import Home
from .link import Link
from .network import Network
from .peer import Peer
from .screen import Screen
from .selfcheck import SelfCheck
from .storage import Storage
from .system import System
from .vault import Vault

STYLE = pathlib.Path(__file__).with_name("style.css")


class App(Home, Network, System, Storage, Camera, Companion, Faces, SelfCheck, Link, Floats, Vault, Screen, Gtk.Application):
    def __init__(self):
        super().__init__(application_id="tw.surface.display", flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.live = None  # 主畫面上會更新的文字；不在主畫面時是 None
        self.up = self.home      # 子頁面的「返回」回到哪裡：主畫面或菜單
        self.wifi_now = "正在確認…"
        self.busy = 0     # 正在執行的連線數；串流時不檢查狀態
        self.kind = None  # 最近一次連線的種類：stream、open、pair
        self.lost = False  # 這次連線是意外中斷，由程式收掉的
        self.started_at = 0
        self.dark = False  # 熄屏時正在試著連線
        self.auto = core.Auto()
        self.beat = 0
        self.adding = False      # 正在安裝或移除瀏覽器
        self.keyboard = None     # 替檔案命名時的懸浮鍵盤
        self.clip = None         # 檔案頁：等著貼上的 (路徑清單, 是不是移動)
        self.job = None          # 檔案頁：正在執行的複製或移動
        self.job_note = ""       # 檔案頁：上一個動作的結果
        self.newest = False      # 檔案頁：依時間排序
        self.popup = False
        self.noticed = None      # 目前顯示的更新提示
        self.installing = False  # 安裝中不熄屏、不連線、不能返回
        self.idle_since = None
        self.probing = False
        self.camera = None  # 鏡頭頁開著時的狀態
        self.checking = None  # 自我檢查正在拍攝
        self.alert = core.BatteryAlert()
        self.empty = 0      # 連續幾次讀到電量耗盡
        self.asked = 0      # 這個時間以前再按一次更新，就不再提醒檔案使用中
        self.locked = core.vault_state() == "open" and os.path.exists(core.LOCKED_FILE)   # 熄屏後鎖著；開機後還沒解鎖不算在這裡
        self.tall = False   # 螢幕是不是直放
        self.shapes = ()    # 目前的畫面在轉向時要調整的部分
        self.tilt, self.tilting = None, False    # 自動轉向：上一次感應到的方向、正在讀取
        self.trail = []     # 從主畫面走到目前頁面的路，用來決定換頁動畫的方向
        self.floats = {}    # 浮在所有畫面上的提示：battery、brightness、mate、timer
        # 陪伴模式：資料、是不是開著（熄屏時也算）、正在顯示的畫面、上次選的卡片
        self.mate, self.mated, self.duo, self.mate_memory = None, False, None, None
        self.cover_made, self.app_icons = {}, {}
        self.pairing_page = None
        self.peer = Peer(core.CONF, lambda kind, body: GLib.idle_add(lambda: (self.mate_heard(kind, body), False)[1]))

    def do_activate(self):
        css = Gtk.CssProvider()
        css.load_from_data(STYLE.read_text(encoding="utf-8"), -1)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.win = Gtk.ApplicationWindow(application=self, title="Phosphor")
        self.win.fullscreen()
        self.watch_screen()
        self.set_motion(core.read_line(core.MOTION_FILE) != "off")
        self.home()
        # 先向 Sway 登記會輸入文字，再顯示視窗。GTK 原本等到第一個輸入框才登記，那時視窗早就有焦點，
        # Sway 不會再通知，懸浮鍵盤就不會出現
        context = Gtk.IMMulticontext()
        context.set_client_widget(self.win)
        context.focus_in()
        context.focus_out()
        Gdk.Display.get_default().sync()
        self.win.present()
        if core.read_line(core.SHARE_FILE) == "on":
            self.background(lambda: core.run(["systemctl", "--user", "start", "surface-camera-share.service"]), lambda _: None)
        GLib.timeout_add_seconds(1, self.tick)
        GLib.timeout_add_seconds(15, self.poll)
        # 電源鍵在子頁面時回到第一頁，在第一頁時熄屏（surface-session back 送來的）
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (self.power_key(), True)[1])
        # 音量鍵調過亮度（surface-brightness 送來的）
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (self.show_brightness(), True)[1])
        self.check_battery()

    def background(self, work, done):
        """在背景執行 work，再回到畫面執行緒呼叫 done(結果)。"""
        def go():
            result = work()
            GLib.idle_add(lambda: (done(result), False)[1])
        threading.Thread(target=go, daemon=True).start()

    def set_motion(self, on):
        """GTK 的總開關：關掉時，上面 CSS 的動畫和漸變都不會播。"""
        self.motion = on
        Gtk.Settings.get_default().set_property("gtk-enable-animations", on)

    def enter(self, name, w):
        """依照走過的路決定換頁動畫：往前、返回，或剛亮屏。同一頁重新整理時不播。"""
        if not self.trail:
            w.add_css_class("enter-wake")
        elif name not in self.trail:
            w.add_css_class("enter-next")
        elif name != self.trail[-1]:
            w.add_css_class("enter-back")
        self.trail = self.trail[:self.trail.index(name)] if name in self.trail else self.trail
        self.trail = self.trail + [name]

    def root(self, w, *shapes):
        """換上整個畫面。shapes：轉向時要調整的部分，會收到「是不是直放」。"""
        self.shapes = shapes
        for shape in shapes:
            shape(self.tall)
        self.win.set_child(w)

    def panel(self):
        """放說明和動作的面板。橫放時在右邊，動作在下；直放時在下方，說明在左、動作在右。主要按鈕都在右下角。"""
        side, info, foot = box(hexpand=False, vexpand=False, margin_end=40, margin_bottom=40), box(gap=16), box(gap=28, vexpand=True, valign=Gtk.Align.END)
        side.add_css_class("side")
        side.append(info)
        side.append(foot)

        def shape(tall):
            side.set_orientation(Gtk.Orientation.HORIZONTAL if tall else Gtk.Orientation.VERTICAL)
            side.set_homogeneous(tall)
            side.set_spacing(56 if tall else 48)
            side.set_size_request(-1 if tall else SIDE, 520 if tall else -1)
            side.set_margin_start(40 if tall else 0)
            side.set_margin_top(0 if tall else 40)
        return side, info, foot, shape

    def frame(self, main, side=None, edge=0, bottom=88):
        """主畫面和每個子頁面共用的版面：內容，加上右邊（直放時是下方）的面板。回傳 (元件, 調整函式)。"""
        w = box(False, gap=0)
        main.set_margin_top(88)
        main.set_hexpand(True)
        main.set_vexpand(True)
        w.append(main)
        if side:
            w.append(side)

        def shape(tall):
            w.set_orientation(Gtk.Orientation.VERTICAL if tall else Gtk.Orientation.HORIZONTAL)
            main.set_margin_start((140 if tall and side else 40 if tall else 112) - edge)
            main.set_margin_end((140 if side else 40) if tall else 80 if side else 112)
            main.set_margin_bottom(56 if tall and side else bottom if side else 40)
            main.set_size_request(PAGE + edge if side else -1, -1)   # 固定寬度，面板的內容變長時才不會推動版面
        return w, shape

    def page(self, title, *content, back=None, side=(), foot=(), note=None, scroll=True, shape=None):
        """子頁面。side、foot：面板上方的說明和下方的動作，都沒有就不放面板。note：標題右邊的文字。"""
        self.live = None
        self.stop_camera()
        head, body = box(False, gap=32), box(gap=36)
        head.append(icon("back", "返回", back or self.up))
        head.append(label(title, "title", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
        if note:
            head.append(note)
        for w in content:
            body.append(w)
        main, panel, shapes = box(gap=56), None, [shape] if shape else []
        if side or foot:
            panel, top, bottom, fit = self.panel()
            shapes.append(fit)
            for where, items in ((top, side), (bottom, foot)):
                for w in items:
                    where.append(w)
        else:       # 沒有面板的頁面，直放時鍵盤要用滿整個寬度，只有標題往內縮
            shapes.append(lambda tall: head.set_margin_start(100 if tall else 0))
        main.append(head)
        main.append(Gtk.ScrolledWindow(child=body, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER) if panel and scroll else body)
        whole, fit = self.frame(main, panel)
        self.enter(title, whole)
        self.root(whole, *shapes, fit)

    def dialog(self, *content):
        """畫面中間的卡片：確認和進度。"""
        self.live = None
        self.stop_camera()
        card = box(gap=44, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        card.add_css_class("popup")
        card.set_size_request(1320, -1)
        for w in content:
            card.append(w)
        self.root(card)
        return card
