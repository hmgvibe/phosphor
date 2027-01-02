"""Wi-Fi、主電腦，以及輸入文字的頁面。"""
import time

from gi.repository import GLib, Gtk

from . import core
from .widgets import box, button, choice, grid, key, label, pair, track


class Network:
    # Wi-Fi
    def wifi_page(self):
        area = box(gap=36)
        state = label("正在搜尋…", "state", wrap=True, xalign=0)
        now, _, more = self.wifi_now.partition("　")
        on = self.wifi_now != core.WIFI_OFF
        again = button("重新搜尋", self.wifi_page, "go")
        area.append(state)
        self.page("Wi-Fi", area, foot=[again],
                  side=[label("目前連線" if on else "目前狀態", "state", xalign=0), label(now, "big", wrap=True, xalign=0), label(more, "state", xalign=0)])
        again.grab_focus()

        def done(result):
            ok, out = result
            nets = core.parse_wifi(out) if ok else []
            state.set_label("點一下就能連線" if nets else out or "找不到 Wi-Fi，請確認附近有可用的網路。")
            area.append(grid(*(choice(n["ssid"], core.wifi_note(n), lambda n=n: self.wifi_join(n), *(["now"] if n["active"] else [])) for n in nets)))
        self.background(lambda: core.run(["nmcli", "-t", "-f", "IN-USE,SIGNAL,FREQ,SECURITY,SSID",
                                     "device", "wifi", "list", "--rescan", "yes"]), done)

    def wifi_join(self, net):
        if net["active"]:
            return
        ssid = net["ssid"]

        def connect(password=None):
            self.page("Wi-Fi", label("正在連線，通常只要幾秒。", "state", xalign=0), back=self.wifi_page,
                      side=[label("正在連線到", "state", xalign=0), label(ssid, "big", wrap=True, xalign=0)])

            def work():
                if password is None:
                    return core.run(["nmcli", "connection", "up", "id", ssid]) if net["secure"] \
                        else core.run(["nmcli", "device", "wifi", "connect", ssid])
                # 密碼從標準輸入傳入，不會出現在程序清單
                return core.run(["nmcli", "--ask", "device", "wifi", "connect", ssid], stdin=password + "\n")

            def done(result):
                ok, out = result
                if ok:
                    self.home()
                elif password is None and net["secure"]:
                    ask()
                else:
                    ask("連線失敗，請檢查密碼。")
            self.background(work, done)

        def ask(note=""):
            self.input_page(f"{ssid} 的密碼", note, "", connect, lambda t: len(t) >= 8, self.wifi_page, "連線", secret=True)
        connect()

    # 主電腦
    def host_page(self):
        def moonlight():
            self.home()   # 連線狀態顯示在主畫面，離開 Moonlight 後也回到那裡
            self.session("open")
        again = button("重新搜尋", self.host_page, "main", "go")
        self.page("主電腦", self.finder(6, 2),
                  side=[label("目前使用", "state", xalign=0), label(core.read_line(core.HOST_FILE) or "還沒設定", "big", wrap=True, xalign=0),
                        label("選好後會開始配對，請在主電腦的 Apollo 輸入畫面上的 PIN。已配對過會直接結束。", "state", wrap=True, xalign=0, margin_top=24)],
                  foot=[*self.mate_host(), pair(button("手動輸入", lambda: self.host_input(self.host_page)), button("打開 Moonlight", moonlight)), again])
        again.grab_focus()

    def finder(self, limit, columns, found=lambda: None):
        """自動搜尋主電腦並列成按鈕。沒找到就一直找，直到離開這個畫面。"""
        area = box(gap=28)
        state = label("正在搜尋主電腦…", "state", wrap=True, xalign=0, max_width_chars=20)
        area.append(state)

        def search():
            self.background(core.find_hosts, done)

        def retry():
            if area.get_root():   # 換頁後就不在視窗裡了
                search()
            return False

        def done(hosts):
            if not area.get_root():
                return
            if not hosts:
                state.set_label("還沒連上網路，請先設定 Wi-Fi。" if hosts is None else
                                "還沒找到，會繼續搜尋。請確認主電腦已開機、Apollo 正在執行，而且兩台連在同一個網路。")
                GLib.timeout_add_seconds(3, retry)
                return
            state.set_label("找到了，點一下就開始配對。")
            rows = []
            for h in hosts[:limit]:
                using = core.read_line(core.HOST_FILE).lower() in (h["save"].lower(), h["address"])
                rows.append(choice(h["name"], ("目前使用　" if using else "") + h["address"],
                                   lambda h=h: self.choose_host(h["save"], h["address"]), "found"))
            area.append(grid(*rows, columns=columns))
            if not self.popup:
                rows[0].grab_focus()
            found()
        search()
        return area

    def choose_host(self, host, *address):
        core.write_line(core.HOST_FILE, host)
        self.home()
        self.session("pair", *address)   # 剛找到的位址一定連得到，配對時直接用它

    def host_input(self, back=None):
        self.input_page("主電腦的 IP 位址或名稱",
                        "按「配對」後，請在主電腦的 Apollo 輸入畫面上的 PIN。已配對過會直接結束。",
                        core.read_line(core.HOST_FILE), self.choose_host, core.valid_host, back or self.home, "配對")

    def input_page(self, title, note, text, accept, check, back, done="確定", secret=False):
        entry = Gtk.Entry(text=text, hexpand=True)
        msg = label(note, "state", wrap=True, xalign=0)

        def ok():
            if check(entry.get_text()):
                accept(entry.get_text())
            else:
                msg.set_label("密碼至少要 8 個字。" if secret else "輸入的內容不正確。")

        def add(ch):
            entry.delete_selection()
            pos = entry.get_position()
            entry.get_buffer().insert_text(pos, ch, -1)
            entry.set_position(pos + 1)
            if shift["on"] and not shift["lock"]:
                set_shift(False)

        def erase():
            before = entry.get_text()
            entry.delete_selection()
            pos = entry.get_position()
            if entry.get_text() == before and pos > 0:
                entry.get_buffer().delete_text(pos - 1, 1)
                entry.set_position(pos - 1)

        # 大寫：按一下只對下一個字有效，連按兩下鎖定
        shift = {"on": False, "lock": False, "at": 0, "key": None, "letters": []}

        def set_shift(on, lock=False):
            shift.update(on=on, lock=lock)
            shift["key"].set_label("大寫鎖定" if lock else "大寫")
            (shift["key"].add_css_class if on else shift["key"].remove_css_class)("held")
            for w, ch in shift["letters"]:
                w.set_label(ch.upper() if on else ch)

        def press_shift():
            now = time.monotonic()
            double = shift["on"] and not shift["lock"] and now - shift["at"] < .4
            shift["at"] = now
            set_shift(double or not shift["on"], double)

        pad = Gtk.Stack(hhomogeneous=True, vhomogeneous=True)
        finish = []   # 兩頁各有一個確定鍵
        for name, letters in (("abc", True), ("symbols", False)):
            grid = Gtk.Grid(column_homogeneous=True, row_homogeneous=True, column_spacing=14, row_spacing=14, hexpand=True)
            for what, col, row, width in core.key_layout(letters):
                if what == "shift":
                    w = shift["key"] = key("大寫", press_shift, "word")
                elif what == "delete":
                    w = key("刪除", erase, "word", repeat=True)
                elif what == "page":
                    other = "symbols" if letters else "abc"
                    w = key("符號" if letters else "ABC", lambda o=other: pad.set_visible_child_name(o), "word", on_release=True)
                elif what == "space":
                    w = key("空白", lambda: add(" "), "word")
                elif what == "ok":
                    w = key(done, ok, "main", on_release=True)
                    finish.append(w)
                elif letters and what.isalpha():
                    w = key(what, lambda ch=what: add(ch.upper() if shift["on"] else ch))
                    shift["letters"].append((w, what))
                else:
                    w = key(what, lambda ch=what: add(ch))
                grid.attach(w, col, row, width, 1)
            pad.add_named(grid, name)

        def changed(*_):
            for w in finish:
                (w.remove_css_class if check(entry.get_text()) else w.add_css_class)("off")

        row = box(False)
        row.append(entry)
        if secret:
            reveal, line = Gtk.ToggleButton(focus_on_click=False, active=True, valign=Gtk.Align.CENTER), box(False)
            reveal.add_css_class("reveal")
            line.append(label("顯示密碼"))
            line.append(track())
            reveal.set_child(line)
            reveal.connect("toggled", lambda w: entry.set_visibility(w.get_active()))
            row.append(reveal)
        area = box(gap=28, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True)
        area.append(row)
        area.append(msg)
        deck = box(halign=Gtk.Align.CENTER)
        deck.add_css_class("deck")
        deck.append(pad)

        def shape(tall):
            area.set_size_request(1544 if tall else 1400, -1)
            deck.set_size_request(1744 if tall else 2040, -1)
        self.page(title, area, deck, back=back, shape=shape)
        entry.connect("changed", changed)
        entry.connect("activate", lambda *_: ok())
        changed()
        entry.grab_focus()
        entry.set_position(-1)
