"""硬碟、檔案和瀏覽器的安裝。"""
import glob
import json
import os
import pathlib
import subprocess
import time

from gi.repository import GLib, Gtk, Pango

from . import core
from .widgets import art, box, button, fact, grid, label, PAGE, pair, segments, switch, tile, words


class Storage:
    # 硬碟：把內建硬碟沒用到的空間變成主電腦的網路磁碟機，由 surface-disk 處理
    def disk_page(self):
        area = box(gap=36)
        state = label("正在檢查硬碟…", "state", wrap=True, xalign=0)
        chart, info, foot = box(gap=36), box(gap=16), box()
        area.append(chart)
        area.append(state)
        self.page("硬碟", area, back=self.files_page, side=[info], foot=[foot])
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
            bar, cells = box(False, gap=6), []
            width = PAGE - 6 * (len(parts) - 1)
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
                cell = box(False, gap=24)
                cell.append(mark)
                cell.append(words(name, note)[0])
                cells.append(cell)
            legend = grid(*cells, columns=3)
            legend.add_css_class("legend")
            chart.append(label(f"整個硬碟　{core.files.size_text(total)}", "head", xalign=0))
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
            address, self.disk_address = fact("找不到時改用", "正在確認…")
            area.append(label("主電腦要填的內容", "head", xalign=0, margin_top=24))
            area.append(grid(fact("位置", f"\\\\{core.DISK_NAME}\\Surface")[0], address, fact("使用者名稱", "display")[0],
                             fact("密碼", core.read_line(core.DISK_PASSWORD))[0]))
            info.append(label("在主電腦上", "state", xalign=0))
            info.append(label("連線網路磁碟機", "big", wrap=True, xalign=0, margin_bottom=16))
            for i, text in enumerate(("打開檔案總管，對「本機」按右鍵，選「連線網路磁碟機」。", "填入畫面上的位置，勾選「使用不同的認證連線」。",
                                      "輸入使用者名稱和密碼。"), 1):
                line = box(False, gap=28)
                line.append(label(str(i), "state", valign=Gtk.Align.START))
                line.append(label(text, "state", wrap=True, xalign=0, hexpand=True))
                info.append(line)
            foot.append(label("Surface 要開著才能使用。重新安裝 Phosphor 會清空這個硬碟，更新則不會。", "state", wrap=True, xalign=0))
            host = core.read_line(core.HOST_FILE)

            def found(address):
                if alive():
                    self.disk_address.set_label(f"\\\\{address}\\Surface" if address else "找不到主電腦，請先開機")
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
                foot.remove(go)
                state.set_label("正在建立資料碟，請不要關機…")
                self.background(lambda: core.run(["systemctl", "--no-ask-password", "start", "surface-disk-create.service"],
                                            timeout=None), created)
            go = button("建立資料碟", create, "main", "go")
            info.append(label("可以建立", "state", xalign=0))
            info.append(label(f"{space:.0f} GB 資料碟", "big", xalign=0))
            foot.append(go)
            go.grab_focus()
        self.background(lambda: core.run(["/usr/local/sbin/surface-disk", "info"]), done)

    # 瀏覽器：沒有預裝，由使用者自己選擇安裝。離開這一頁時安裝會繼續
    def browser_page(self):
        area, info, foot = box(gap=36), box(gap=16), box(gap=28)
        self.page("瀏覽器", area, side=[info], foot=[foot])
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
                    remove.set_label("再按一次移除，書籤和登入也會刪除")
                    return
                work("remove", *which)
                draw()
            remove = button(f"移除 {name}", drop)
            return remove

        def old_browser():
            """改用 Brave 以前裝的 Firefox：資料還在，留著讓使用者比較或搬書籤。"""
            if not core.browser_version(core.FIREFOX_APP):
                return
            area.append(label("原本的 Firefox", "head", xalign=0, margin_top=24))
            area.append(pair(button("打開原本的 Firefox", lambda: start("firefox")), dropper("Firefox", "firefox")))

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
            for where in (area, info, foot):
                while where.get_first_child():
                    where.remove(where.get_first_child())
            put = info.append
            if kind == "on":
                put(label("已安裝，會自動更新", "state", xalign=0))
                put(label("Brave", "big", xalign=0))
                put(label("版本 " + version, "state", xalign=0))
                facts = [("下載的檔案", "存到資料碟的「下載」，主電腦也看得到" if core.read_line(core.DISK_STATUS) else "留在這台 Surface"),
                         ("返回主畫面", "短按電源鍵，下次會恢復分頁"), ("音量", "開著瀏覽器時按音量鍵"), ("換上一頁、下一頁", "單指左右滑動")]
                area.append(grid(*(fact(*f)[0] for f in facts)))
                last = core.browser_last(core.read_line(core.BROWSER_LAST))
                if last:
                    area.append(label("上次使用", "head", xalign=0, margin_top=24))
                    area.append(grid(*(fact(*f)[0] for f in last)))
                put(switch("降溫模式", "限制處理器速度，網頁會開得稍慢", core.read_line(core.COOL_FILE) != "off",
                           lambda on: core.write_line(core.COOL_FILE, "on" if on else "off")))
            else:
                put(label("還沒有安裝" if kind != "busy" else text, "state", xalign=0))
                put(label("Brave", "big", xalign=0))
                area.append(grid(*(fact(*f)[0] for f in (
                    ("用途", "主電腦沒開時，也能上網、看影片"), ("廣告", "內建擋廣告"), ("換上一頁、下一頁", "單指左右滑動"), ("不需要時", "可以隨時移除")))))
            if problem or text and kind != "busy":
                put(label(problem or text, "warn", wrap=True, xalign=0))
            if kind == "busy":
                self.browser_bar = Gtk.ProgressBar(fraction=part, margin_top=24, margin_bottom=24)
                put(self.browser_bar)
                if self.adding != "remove":
                    put(label("可以先離開這一頁，會在背景繼續安裝。", "state", wrap=True, xalign=0))
                return
            if kind == "on":
                go = button("打開瀏覽器", start, "main", "go")
                foot.append(dropper("Brave"))
            else:
                put(label("從 Brave 官方的 GitHub 下載約 220 MB，安裝後占用約 490 MB。", "state", wrap=True, xalign=0))

                def add():
                    work("install")
                    draw()
                go = button("安裝 Brave", add, "main", "go")
            foot.append(go)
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
        area = box()
        info = label("", "state", wrap=True, xalign=0)

        def service(what, then):
            self.background(lambda: core.run(["systemctl", "--no-ask-password", "start", f"surface-usb-{what}.service"]), then)

        def eject():
            out.set_sensitive(False)
            def done(result):
                seen[2] = "可以拔掉隨身碟了。" if result[0] else ""
                draw()
            service("eject", done)
        out = button("安全退出隨身碟", eject, "go")
        self.page("檔案", area, side=[label("隨身碟", "big", xalign=0), info], foot=[out], back=self.settings_page)
        seen = [None, None, "", True]  # 插著的 USB 裝置、目前列出的位置、退出後的提示、第一次畫

        def draw():
            if not area.get_root():
                return
            found = core.files.places(os.path.expanduser("~"))
            seen[1] = found
            while area.get_first_child():
                area.remove(area.get_first_child())
            tiles = [tile(name, core.files.free_text(path), lambda name=name, path=path: self.folder_page(name, path, path), "tall",
                          picture="usb" if path.startswith(core.files.MEDIA) else "folder" if path == core.files.SHARED else "download")[0] for name, path in found]
            if os.path.exists(core.INSTALLED):
                tiles.append(tile("硬碟空間與資料碟", core.disk_state(core.read_line(core.DISK_STATUS))[1], self.disk_page, "tall", picture="disk")[0])
            area.append(grid(*tiles))
            area.get_last_child().set_vexpand(False)
            if seen[3]:
                seen[3] = False
                tiles[0].grab_focus()
            sticks = any(p.startswith(core.files.MEDIA) for _, p in found)
            out.set_visible(sticks)
            out.set_sensitive(not self.job)
            problem = core.read_line(core.USB_ERROR)
            info.set_label(problem or ("拔掉以前，請先按「安全退出隨身碟」。" if sticks else seen[2] or "插上隨身碟就會出現在這裡。"))
            (info.add_css_class if problem else info.remove_css_class)("warn")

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

        def order(i):
            self.newest = bool(i)
            again()

        def create():
            self.name_page("新資料夾", "", lambda name: core.files.new_folder(folder, name), again)
        listing, info, foot = box(gap=36), box(gap=16), box(gap=28)
        self.page(place if folder == root else os.path.basename(folder), listing, back=back, side=[info], foot=[foot])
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
            if info.get_root():
                again()

        def view():
            if not (core.browser_version() or core.browser_version(core.FIREFOX_APP)):
                self.job_note = "要先在「菜單」→「瀏覽器」安裝 Brave，才能在這裡打開檔案。"
            elif not self.busy:
                self.job_note, opening[0] = "正在打開…短按電源鍵可以回到這裡", True
                self.session("browser", pathlib.Path(picked[0]).as_uri())
            draw_panel()

        def take(move):
            self.clip, self.job_note = (list(picked), move), ""
            for w in rows:
                w.set_active(False)
            draw_panel()

        def paste():
            (paths, move), self.clip = self.clip, None
            self.job = job = core.files.Transfer(paths, folder, move)

            def done(problem):
                self.job = None
                finish(problem or ("已移動。" if move else "已複製。"))
            self.background(lambda: attempt(job.run), done)
            draw_panel()

        def drop():
            self.clip = None
            draw_panel()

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

        def draw_panel():
            """面板跟著目前在做的事改變：複製中、等著貼上、選了檔案，或什麼都沒選。"""
            for where in (info, foot):
                while where.get_first_child():
                    where.remove(where.get_first_child())

            def head(small, big, *more):
                for w in (label(small, "state", xalign=0), label(big, "big", wrap=True, xalign=0, lines=3, ellipsize=Pango.EllipsizeMode.END), *more):
                    info.append(w)
            put = foot.append
            note = label(self.job_note, "state", xalign=0, wrap=True)
            if self.job:
                job, part = self.job, label("", "state", xalign=0)
                line = Gtk.ProgressBar(margin_top=24)
                head("正在移動" if job.move else "正在複製", f"{len(job.paths)} 個項目", line, part)
                put(button("取消", job.cancel, "go"))

                def show():
                    if self.job is not job or not part.get_root():
                        return False
                    done = min(1, job.done / job.size) if job.size else 0
                    line.set_fraction(done)
                    part.set_label(f"{done:.0%}")
                    return True
                show()
                GLib.timeout_add(300, show)
            elif self.clip:
                paths, move = self.clip
                head("移動到這裡？" if move else "複製到這裡？", os.path.basename(paths[0]) if len(paths) == 1 else f"{len(paths)} 個項目",
                     label("可以先打開別的資料夾，再按下面的按鈕。", "state", wrap=True, xalign=0))
                put(button("取消", drop))
                put(button("移到這裡" if move else "貼到這裡", paste, "main", "go"))
            elif picked:
                one = picked[0] if len(picked) == 1 else ""
                head("已選取", os.path.basename(one) if one else f"{len(picked)} 個項目", note)
                remove = button("刪除", lambda: erase(remove))
                put(remove)
                if one:
                    put(button("重新命名", rename))
                put(pair(button("複製", lambda: take(False)), button("移動", lambda: take(True))))
                if one and core.files.viewable(one) and not core.files.is_folder(one):
                    put(button("打開", view, "main", "go"))
            else:
                head("這個資料夾", f"{len(found)} 個項目" if found else "沒有檔案", note if self.job_note else
                     label("點檔案就會選取。要選資料夾，請點它左邊的圖示。" if found else "", "state", wrap=True, xalign=0))
                put(segments(("依名稱", "依時間"), int(self.newest), order)[0])
                put(button("新資料夾", create, "go"))

        def add(item):
            name, inside, _, _ = item
            path = os.path.join(folder, name)
            pick = Gtk.ToggleButton(focus_on_click=False, valign=Gtk.Align.CENTER)
            pick.add_css_class("pick")
            pick.set_child(art("folder" if inside else "file"))

            def toggled(w):
                on = w.get_active()
                w.set_child(label("✓") if on else art("folder" if inside else "file"))
                (picked.append if on else picked.remove)(path)
                (row.add_css_class if on else row.remove_css_class)("picked")
                self.job_note = ""
                draw_panel()
            pick.connect("toggled", toggled)
            rows.append(pick)
            open_it = (lambda: self.folder_page(place, root, path)) if inside else (lambda: pick.set_active(not pick.get_active()))
            main = button("", open_it, "file")
            lines, top, _ = words(name, core.files.note(item))
            top.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            line = box(False)
            line.append(lines)
            if inside:
                line.append(label("›", "state"))
            main.set_child(line)
            main.set_hexpand(True)
            row = box(False, gap=0)
            row.add_css_class("entry")
            row.append(pick)
            row.append(main)
            return row

        try:
            found = core.files.listing(folder, self.newest)
        except core.files.Problem as e:
            found = []
            self.job_note = f"無法打開這個資料夾：{e}"
        listing.append(grid(*(add(item) for item in found[:core.files.LIMIT])))
        if len(found) > core.files.LIMIT:
            listing.append(label(f"還有 {len(found) - core.files.LIMIT} 個沒有列出，請在主電腦上整理。", "state", xalign=0))
        draw_panel()

        def watch():
            if not info.get_root():
                return False
            if opening[0] and not self.busy:    # 瀏覽器關閉了
                opening[0], self.job_note = False, ""
                draw_panel()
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
        row, area = box(False), box(gap=28, halign=Gtk.Align.CENTER)
        row.append(entry)
        row.append(button("確定", ok, "main", "save"))
        area.append(row)
        area.append(note)
        self.page(title, area, back=back, shape=lambda tall: (area.set_size_request(1544, -1), area.set_margin_top(240 if tall else 80)))
        entry.connect("activate", ok)
        entry.grab_focus()
        # 選取副檔名前面的部分，直接打字就能換掉
        end = text.rfind(".")
        entry.select_region(0, end if end > 0 else -1)
        try:
            self.keyboard = subprocess.Popen(["surface-keyboard"])
        except OSError:
            note.set_label("懸浮鍵盤無法啟動，請接上實體鍵盤。")
