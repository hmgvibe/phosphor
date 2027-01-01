"""硬碟、檔案和瀏覽器的安裝。"""
import glob
import json
import os
import pathlib
import subprocess
import time

from gi.repository import GLib, Gtk, Pango

from . import core
from .widgets import box, button, choice, label, switch


class Storage:
    # 硬碟：把內建硬碟沒用到的空間變成主電腦的網路磁碟機，由 surface-disk 處理
    def disk_page(self):
        area = box(gap=28, margin_top=24)
        state = label("正在檢查硬碟…", "state", wrap=True, xalign=0)
        chart = box(gap=24, margin_bottom=12)
        area.append(chart)
        area.append(state)
        self.page("硬碟", area, back=self.files_page)
        alive = lambda: bool(area.get_root())
        shown = [None]

        def draw(result):
            """整個硬碟的空間分佈：一條照比例的長條，下面是每一段的名稱和大小。"""
            got = core.disk_map(result[1]) if result[0] else (0, [])
            if not alive() or got == shown[0]:
                return
            shown[0] = got
            while chart.get_first_child():
                chart.remove(chart.get_first_child())
            total, parts = got
            if not parts:
                return
            bar, legend = box(False, gap=6), box(False, gap=28, homogeneous=True)
            legend.add_css_class("legend")
            width = 2736 - 2 * 112 - 6 * (len(parts) - 1)
            for (kind, name, _, note, used), w in zip(parts, core.bar_widths([p[2] for p in parts], width)):
                part = box(False, gap=0)
                part.add_css_class("part")
                part.add_css_class(kind)
                part.set_size_request(w, -1)
                if used:
                    fill = box(gap=0)
                    fill.add_css_class("used")
                    fill.set_size_request(max(4, int(w * min(1, used))), -1)
                    part.append(fill)
                bar.append(part)
                mark = box(gap=0, valign=Gtk.Align.CENTER)
                mark.add_css_class("mark")
                mark.add_css_class(kind)
                head = box(False, gap=16)
                head.append(mark)
                head.append(label(name, "name", xalign=0, ellipsize=Pango.EllipsizeMode.END))
                cell = box(gap=2)
                cell.append(head)
                cell.append(label(note, "note", xalign=0, ellipsize=Pango.EllipsizeMode.END))
                legend.append(cell)
            chart.append(label(f"整個硬碟　{core.files.size_text(total)}", "state", xalign=0))
            chart.append(bar)
            chart.append(legend)

        def measure():
            """每 5 秒重算一次；剛建立資料碟時也會呼叫。"""
            if alive():
                self.background(lambda: core.run(core.LSBLK), draw)
            return alive()
        measure()
        GLib.timeout_add_seconds(5, measure)

        def ready():
            """資料碟可以用了：列出連線方法。"""
            area.remove(state)
            measure()
            cells = {}
            for key_id, name, text in (
                    ("path", "位置", f"\\\\{core.DISK_NAME}\\Surface"), ("ip", "找不到時改用", "正在確認…"),
                    ("user", "使用者名稱", "display"), ("password", "密碼", core.read_line(core.DISK_PASSWORD))):
                card = box(False, gap=28)
                card.add_css_class("item")
                card.append(label(name, "note", xalign=0, width_chars=14))
                cells[key_id] = label(text, "name", xalign=0, hexpand=True)
                card.append(cells[key_id])
                area.append(card)
            area.append(label("在主電腦的檔案總管對「本機」按右鍵，選「連線網路磁碟機」，填入上面的位置，並勾選「使用不同的認證連線」。\n"
                              "Surface 要開著才能使用。重新安裝 Phosphor 會清空這個硬碟，更新則不會。", "state",
                              wrap=True, xalign=0, margin_top=20))
            host = core.read_line(core.HOST_FILE)

            def found(address):
                if alive():
                    cells["ip"].set_label(f"\\\\{address}\\Surface" if address else "找不到主電腦，請先開機")
            self.background(lambda: core.own_address(host), found)

        def wait(left):
            """等分享服務啟動。"""
            if not alive():
                return False
            kind, _, text = core.disk_state(core.read_line(core.DISK_STATUS))
            if kind == "on":
                ready()
                return False
            if kind == "error" or not left:
                state.set_label(text or "資料碟還沒準備好，請稍後再打開這一頁。")
                return False
            GLib.timeout_add(1000, lambda: wait(left - 1))
            return False

        def created(result):
            if not alive():
                return
            if result[0]:
                wait(30)
            else:
                state.set_label(core.read_line(core.DISK_ERROR) or result[1][-200:] or "無法建立資料碟。")

        def done(result):
            if not alive():
                return
            try:
                got = json.loads(result[1])
                data, space = got["data"], got["space"] / (1 << 30)
            except (ValueError, KeyError, TypeError):
                state.set_label(result[1][-200:] or "無法檢查硬碟。")
                return
            if data:
                wait(15)
                return
            if space < 4:
                state.set_label("內建硬碟沒有足夠的空白空間。")
                return
            state.set_label(f"內建硬碟還有 {space:.0f} GB 沒有使用。\n"
                            "建立資料碟後，主電腦會多一個可以存檔的網路磁碟機。系統、Wi-Fi、配對和設定都不會改變。")

            def create():
                area.remove(go)
                state.set_label("正在建立資料碟，請不要關機…")
                self.background(lambda: core.run(["systemctl", "--no-ask-password", "start", "surface-disk-create.service"],
                                            timeout=None), created)
            go = button(f"建立 {space:.0f} GB 資料碟", create, "main", "go")
            area.append(go)
            go.grab_focus()
        self.background(lambda: core.run(["/usr/local/sbin/surface-disk", "info"]), done)

    # 瀏覽器：沒有預裝，由使用者自己選擇安裝。離開這一頁時安裝會繼續
    def browser_page(self):
        area = box(gap=28, margin_top=24)
        self.page("瀏覽器", area)
        shown = [None]

        def work(*command):
            if self.adding:
                return
            self.adding = command[0]
            shown[0] = None

            def done(result):
                self.adding = False
                if area.get_root():
                    shown[0] = None
                    draw("" if result[0] else result[1][-200:])
            self.background(lambda: core.run(["surface-browser", *command], timeout=None), done)

        def start(*which):
            self.home()    # 關閉瀏覽器後回到主畫面
            self.session("browser", *which)

        def dropper(name, *which):
            """移除的按鈕：10 秒內按兩次才算。"""
            asked = [0]

            def drop():
                if time.monotonic() > asked[0]:
                    asked[0] = time.monotonic() + 10
                    remove.set_label("再按一次確定移除，書籤和登入狀態也會刪除")
                    return
                work("remove", *which)
                draw()
            remove = button(f"移除 {name}", drop, "choice")
            return remove

        def old_browser():
            """改用 Brave 以前裝的 Firefox：資料還在，留著讓使用者比較或搬書籤。"""
            if not core.browser_version(core.FIREFOX_APP):
                return
            line = box(False, gap=28, homogeneous=True)
            line.append(button("打開原本的 Firefox", lambda: start("firefox"), "choice"))
            line.append(dropper("Firefox", "firefox"))
            area.append(line)

        def card(name, text):
            line = box(False, gap=28)
            line.add_css_class("item")
            line.append(label(name, "note", xalign=0, width_chars=14))
            line.append(label(text, "name", xalign=0, hexpand=True))
            area.append(line)

        def draw(problem=""):
            version = core.browser_version()
            kind, short, text, part = core.browser_state(version, core.read_line(core.BROWSER_STATUS))
            if self.adding and kind != "busy":     # 剛按下，還沒有進度
                kind, short, text, part = "busy", "", "正在移除…" if self.adding == "remove" else "正在準備下載…", 0
            elif kind == "busy" and not self.adding:   # 主畫面曾經重新啟動，之前的安裝已經中斷
                kind, text = "", ""
            if (kind, text) == shown[0]:
                if kind == "busy":
                    self.browser_bar.set_fraction(part)
                return
            shown[0] = (kind, text)
            while area.get_first_child():
                area.remove(area.get_first_child())
            if kind == "busy":
                area.append(label(text, "state", xalign=0))
                self.browser_bar = Gtk.ProgressBar(fraction=part)
                area.append(self.browser_bar)
                if self.adding != "remove":
                    area.append(label("可以先離開這一頁，會在背景繼續安裝。", "state", xalign=0))
                return
            if problem or text:
                area.append(label(problem or text, "warn", wrap=True, xalign=0))
            if kind == "on":
                card("版本", f"Brave {version}，會自動更新")
                card("下載的檔案", "存到資料碟的「下載」，主電腦也看得到" if core.read_line(core.DISK_STATUS) else "留在這台 Surface")
                card("返回主畫面", "短按電源鍵，下次會恢復分頁")
                card("音量", "開著瀏覽器時按音量鍵")
                last = core.browser_last(core.read_line(core.BROWSER_LAST))
                if last:
                    card("上次使用", last)
                bar = box(False)
                bar.add_css_class("bar")
                bar.append(label("開著瀏覽器時限制處理器速度，網頁會開得稍慢", "state", xalign=0, hexpand=True))
                bar.append(switch("降溫模式", core.read_line(core.COOL_FILE) != "off",
                                  lambda on: core.write_line(core.COOL_FILE, "on" if on else "off")))
                area.append(bar)
                go = button("打開瀏覽器", start, "main", "go")
                area.append(go)
                area.append(dropper("Brave"))
            else:
                area.append(label("主電腦沒開的時候，也可以直接在 Surface 上網、看影片。\n"
                                  "會從 Brave 官方的 GitHub 下載，約 220 MB，安裝後占用約 490 MB。內建擋廣告，左右滑動可以換上一頁、下一頁。\n"
                                  "不需要時可以隨時移除。", "state", wrap=True, xalign=0))

                def add():
                    work("install")
                    draw()
                go = button("安裝 Brave", add, "main", "go")
                area.append(go)
            old_browser()
            go.grab_focus()

        def refresh():
            if not area.get_root():
                return False
            draw()     # 沒有變化時不會重畫
            return True
        draw()
        GLib.timeout_add(500, refresh)

    # 檔案：先選位置，再瀏覽資料夾。實際動作都在 files.py
    def files_page(self):
        area = box(gap=28, margin_top=24)

        def service(what, then):
            self.background(lambda: core.run(["systemctl", "--no-ask-password", "start", f"surface-usb-{what}.service"]), then)

        def eject():
            out.set_sensitive(False)
            def done(result):
                seen[2] = "可以拔掉隨身碟了。" if result[0] else ""
                draw()
            service("eject", done)
        out = button("安全退出隨身碟", eject)
        self.page("檔案", area, actions=(out,), back=self.settings_page)
        seen = [None, None, "", True]  # 插著的 USB 裝置、目前列出的位置、退出後的提示、第一次畫

        def draw():
            if not area.get_root():
                return
            found = core.files.places(os.path.expanduser("~"))
            seen[1] = found
            while area.get_first_child():
                area.remove(area.get_first_child())
            for name, path in found:
                area.append(choice(name, core.files.free_text(path), lambda name=name, path=path: self.folder_page(name, path, path)))
            if os.path.exists(core.INSTALLED):
                area.append(choice("硬碟空間與資料碟", core.disk_state(core.read_line(core.DISK_STATUS))[1], self.disk_page))
            if seen[3]:
                seen[3] = False
                area.get_first_child().grab_focus()
            sticks = any(p.startswith(core.files.MEDIA) for _, p in found)
            out.set_visible(sticks)
            out.set_sensitive(not self.job)
            problem = core.read_line(core.USB_ERROR)
            area.append(label(problem or ("" if sticks else seen[2]) or ("" if sticks else "插上隨身碟就會出現在這裡。"),
                              "warn" if problem else "state", wrap=True, xalign=0))

        def look():
            """插上或拔掉隨身碟時自動更新。"""
            if not area.get_root():
                return False
            now = sorted(glob.glob("/dev/disk/by-path/*-usb-*"))
            if now != seen[0]:
                first, seen[0] = seen[0] is None, now
                if now or not first:
                    service("mount", lambda _: draw())
            elif core.files.places(os.path.expanduser("~")) != seen[1]:
                draw()
            return True
        draw()
        look()
        GLib.timeout_add_seconds(2, look)

    def folder_page(self, place, root, folder):
        picked, rows = [], []
        again = lambda: self.folder_page(place, root, folder)
        parent = os.path.dirname(folder)
        back = self.files_page if folder == root else lambda: self.folder_page(place, root, parent)

        def order():
            self.newest = not self.newest
            again()

        def create():
            self.name_page("新資料夾", "", lambda name: core.files.new_folder(folder, name), again)
        listbox, bar = box(gap=14), box(False, gap=20)
        bar.add_css_class("bar")
        self.page(place if folder == root else os.path.basename(folder),
                  Gtk.ScrolledWindow(child=listbox, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), bar, back=back,
                  actions=(button("依時間" if self.newest else "依名稱", order), button("新資料夾", create)))
        opening = [False]

        def attempt(work):
            """在背景執行，回傳錯誤說明；成功是空白。"""
            try:
                work()
            except core.files.Problem as e:
                return str(e)
            return ""

        def finish(problem):
            self.job_note = problem
            if bar.get_root():
                again()

        def view():
            if not (core.browser_version() or core.browser_version(core.FIREFOX_APP)):
                self.job_note = "要先在「菜單」→「瀏覽器」安裝 Brave，才能在這裡打開檔案。"
            elif not self.busy:
                self.job_note, opening[0] = "正在打開…短按電源鍵可以回到這裡", True
                self.session("browser", pathlib.Path(picked[0]).as_uri())
            draw_bar()

        def take(move):
            self.clip, self.job_note = (list(picked), move), ""
            for w in rows:
                w.set_active(False)
            draw_bar()

        def paste():
            (paths, move), self.clip = self.clip, None
            self.job = job = core.files.Transfer(paths, folder, move)

            def done(problem):
                self.job = None
                finish(problem or ("已移動。" if move else "已複製。"))
            self.background(lambda: attempt(job.run), done)
            draw_bar()

        def drop():
            self.clip = None
            draw_bar()

        def erase(w):
            text = f"再按一次刪除 {len(picked)} 個，無法復原"
            if w.get_label() != text:
                w.set_label(text)
                return
            w.set_sensitive(False)
            self.background(lambda: attempt(lambda: core.files.delete(list(picked))), lambda problem: finish(problem or "已刪除。"))

        def rename():
            old = picked[0]
            self.name_page("重新命名", os.path.basename(old), lambda name: core.files.rename(old, name), again)

        def draw_bar():
            while bar.get_first_child():
                bar.remove(bar.get_first_child())
            put = bar.append
            bar.set_visible(bool(self.job or self.clip or picked or self.job_note))
            if self.job:
                job, words = self.job, label("", "state", xalign=0, width_chars=12)
                line = Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER)
                for w in (words, line, button("取消", job.cancel)):
                    put(w)

                def show():
                    if self.job is not job or not words.get_root():
                        return False
                    part = min(1, job.done / job.size) if job.size else 0
                    line.set_fraction(part)
                    words.set_label(f"正在{'移動' if job.move else '複製'} {part:.0%}")
                    return True
                show()
                GLib.timeout_add(300, show)
            elif self.clip:
                paths, move = self.clip
                put(label(f"{'移動' if move else '複製'} {len(paths)} 個到這裡？", "state", xalign=0, hexpand=True))
                put(button("取消", drop))
                put(button("移到這裡" if move else "貼到這裡", paste, "main"))
            elif picked:
                one = picked[0] if len(picked) == 1 else ""
                # 有提示時先顯示提示，例如還沒安裝瀏覽器
                put(label(self.job_note or (os.path.basename(one) if one else f"已選 {len(picked)} 個"), "state", xalign=0,
                          hexpand=True, ellipsize=Pango.EllipsizeMode.MIDDLE))
                if one and core.files.viewable(one) and not core.files.is_folder(one):
                    put(button("打開", view, "main"))
                put(button("複製", lambda: take(False)))
                put(button("移動", lambda: take(True)))
                if one:
                    put(button("重新命名", rename))
                remove = button("刪除", lambda: erase(remove), "danger")
                put(remove)
            elif self.job_note:
                put(label(self.job_note, "state", xalign=0, hexpand=True, wrap=True))

        def add(item):
            name, inside, _, _ = item
            path = os.path.join(folder, name)
            pick = Gtk.ToggleButton(label="○", focus_on_click=False)
            pick.add_css_class("pick")

            def toggled(w):
                on = w.get_active()
                w.set_label("✓" if on else "○")
                (picked.append if on else picked.remove)(path)
                self.job_note = ""
                draw_bar()
            pick.connect("toggled", toggled)
            rows.append(pick)
            open_it = (lambda: self.folder_page(place, root, path)) if inside else (lambda: pick.set_active(not pick.get_active()))
            main = button("", open_it, "file")
            line = box(False)
            line.append(label(name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.MIDDLE))
            line.append(label(core.files.note(item), "note"))
            line.append(label("›" if inside else "", "kind", width_chars=2))
            main.set_child(line)
            main.set_hexpand(True)
            row = box(False, gap=14)
            row.append(pick)
            row.append(main)
            listbox.append(row)

        try:
            found = core.files.listing(folder, self.newest)
        except core.files.Problem as e:
            found = []
            self.job_note = f"無法打開這個資料夾：{e}"
        for item in found[:core.files.LIMIT]:
            add(item)
        if len(found) > core.files.LIMIT:
            listbox.append(label(f"還有 {len(found) - core.files.LIMIT} 個沒有列出，請在主電腦上整理。", "state", xalign=0))
        if not found:
            listbox.append(label("這裡沒有檔案。", "state", xalign=0))
        draw_bar()

        def watch():
            if not bar.get_root():
                return False
            if opening[0] and not self.busy:    # 瀏覽器關閉了
                opening[0], self.job_note = False, ""
                draw_bar()
            return True
        GLib.timeout_add_seconds(1, watch)

    def name_page(self, title, text, accept, back):
        """輸入檔名。用懸浮鍵盤，才能輸入中文。accept 遇到問題時丟出 files.Problem。"""
        entry = Gtk.Entry(text=text, hexpand=True)
        note = label("", "warn", wrap=True, xalign=0)

        def ok(*_):
            try:
                accept(entry.get_text())
            except core.files.Problem as e:
                note.set_label(str(e))
            else:
                self.job_note = ""
                back()
        row = box(False)
        row.append(entry)
        row.append(button("確定", ok, "main", "choice"))
        self.page(title, row, note, back=back)
        entry.connect("activate", ok)
        entry.grab_focus()
        # 選取副檔名前面的部分，直接打字就能換掉
        end = text.rfind(".")
        entry.select_region(0, end if end > 0 else -1)
        try:
            self.keyboard = subprocess.Popen(["surface-keyboard"])
        except OSError:
            note.set_label("懸浮鍵盤無法啟動，請接上實體鍵盤。")
