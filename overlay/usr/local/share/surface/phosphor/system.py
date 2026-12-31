"""系統檢查與更新、安裝到內建硬碟、電源。"""
import os
import time

from gi.repository import GLib, Gtk, Pango

from . import core
from .widgets import box, button, label, switch


class System:
    # 檢查與電源
    def check_page(self):
        summary = label("檢查中…", "state")
        results = Gtk.Grid(column_homogeneous=True, column_spacing=20, row_spacing=16)
        row = box(False)
        row.add_css_class("bar")
        version = "Phosphor 版本 " + (core.read_line("/etc/phosphor-version") or "?")
        info = label(version, "state", xalign=0, hexpand=True, wrap=True)
        row.append(info)
        if os.path.exists(core.INSTALLED):
            row.append(switch("自動更新", core.read_line(core.UPDATE_FILE) != "off",
                              lambda on: core.write_line(core.UPDATE_FILE, "on" if on else "off")))
            start = lambda: self.background(
                lambda: core.run(["systemctl", "--no-ask-password", "start", "surface-update.service"], timeout=None), lambda _: None)
            action = button("檢查更新", start)
            restart = button("重新開機並更新", lambda: self.apply_update(info), "main")
            row.append(action)
            row.append(restart)

            def show():
                if not row.get_root():
                    return False
                state, text = core.update_text(core.read_line(core.UPDATE_STATUS), core.read_line(core.UPDATE_STATE + "failed"),
                                          core.read_line(core.UPDATE_STATE + "ready"))
                if time.monotonic() > self.asked:   # 不要蓋掉「檔案使用中」的提醒
                    info.set_label(version + ("　" + text if text else ""))
                action.set_sensitive(state not in ("checking", "downloading", "preparing"))
                restart.set_visible(state == "ready")
                return True
            restart.set_visible(False)
            GLib.timeout_add_seconds(1, show)
        else:
            action = button("安裝到這台 Surface…", self.install_page)
            row.append(action)
        scroll = box(gap=20)
        scroll.append(results)
        streams = core.read_streams()[-5:]
        if streams:
            scroll.append(label("最近的串流", "state", xalign=0, margin_top=28))
            for r in reversed(streams):
                name, note = core.stream_text(r)
                card = box(False, gap=28)
                card.add_css_class("item")
                card.append(label(name, "name", xalign=0, hexpand=True))
                card.append(label(note, "note"))
                scroll.append(card)
        tools = box(False)
        tools.add_css_class("bar")
        tip = label("鏡頭和觸控要在這台 Surface 上檢查", "state", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        tools.append(tip)

        def report():
            save.set_sensitive(False)
            tip.set_label("正在整理紀錄…")
            self.background(core.save_report, lambda r: (tip.set_label(r[1]), save.set_sensitive(True)))

        def terminal():
            self.home()
            self.session("terminal")
        checked = core.read_selftest()
        fresh = checked and checked["version"] == (core.read_line("/etc/phosphor-version") or "?")
        if fresh:
            bad = sum(not ok for ok, _, _ in checked["items"])
            tip.set_label(f"自我檢查：{bad} 項有問題" if bad else "自我檢查：全部正常")
        save = button("存下回報", report)
        for b in (button("自我檢查", self.selfcheck_page, *([] if fresh else ["main"])), save, button("終端機", terminal)):
            tools.append(b)
        self.page("系統檢查", Gtk.ScrolledWindow(vexpand=True, child=scroll), row, tools, actions=[summary])
        action.grab_focus()

        def done(result):
            items = core.parse_check(result[1])
            bad = sum(state == "bad" for state, _, _ in items)
            summary.set_label(f"{bad} 項需要注意" if bad else "全部正常" if items else "無法檢查：" + result[1][-80:])
            for i, (state, name, note) in enumerate(items):
                card = box(False, gap=28)
                card.add_css_class("item")
                card.append(label("●", "dot", *([state] if state else [])))
                words = box(gap=2, valign=Gtk.Align.CENTER, hexpand=True)
                words.append(label(name, "name", xalign=0, ellipsize=Pango.EllipsizeMode.END))
                if note:
                    words.append(label(note, "note", xalign=0, ellipsize=Pango.EllipsizeMode.END))
                card.append(words)
                results.attach(card, i % 2, i // 2, 1, 1)
        self.background(lambda: core.run(["surface-check"]), done)

    # 安裝到內建硬碟。會清空硬碟，所以要勾選兩項、再到下一頁確認
    def install_page(self):
        state = label("正在檢查內建硬碟…", "state", wrap=True, xalign=0)
        area = box(gap=36, margin_top=40)
        area.append(state)
        self.page("安裝到這台 Surface", area, back=self.check_page)

        def done(result):
            if not area.get_root():
                return
            target = core.install_target(result[1]) if result[0] else None
            if not target:
                state.set_label(result[1] or "無法檢查內建硬碟。")
                return
            state.set_label(f"內建硬碟：{target['model']}　{target['gb']} GB\n目前內容：{target['content']}")
            area.append(label("整個內建硬碟會被清空，包括 Windows 和裡面所有檔案，無法復原。", "warn", wrap=True, xalign=0))
            area.append(label("這支隨身碟上的系統、Wi-Fi、配對和設定會照現在的樣子搬過去。隨身碟不會改動。\n"
                              "系統會占用 8 GB，其餘空間會變成主電腦可以使用的資料碟。\n"
                              "需要幾分鐘，請接上電源，過程中不要關機或拔掉隨身碟。", "state", wrap=True, xalign=0))
            go = button("下一步", lambda: self.install_confirm(target), "choice", "danger")
            go.set_sensitive(False)
            checks = []
            for text in ("Surface 上要保留的檔案都已經備份",
                         "已做好 Windows 復原隨身碟，或確定不再需要 Windows"):
                b = Gtk.ToggleButton(focus_on_click=False)
                b.add_css_class("option")
                line = box(False)
                line.append(label(text, xalign=0, hexpand=True))
                mark = label("按一下確認", "note")
                line.append(mark)
                b.set_child(line)

                def toggled(w, mark=mark):
                    mark.set_label("✓ 已確認" if w.get_active() else "按一下確認")
                    go.set_sensitive(all(c.get_active() for c in checks))
                b.connect("toggled", toggled)
                checks.append(b)
                area.append(b)
            area.append(go)
            checks[0].grab_focus()
        self.background(lambda: core.run(["/usr/local/sbin/surface-install", "info"]), done)

    def install_confirm(self, target):
        cancel = button("取消", self.home, "choice")
        row = box(False, gap=36, homogeneous=True, margin_top=60)
        row.append(cancel)
        row.append(button("清空並安裝", lambda: self.install(target), "choice", "danger"))
        self.page("最後確認", label(f"要清空 {target['model']}（{target['gb']} GB，{target['content']}）並安裝 Phosphor 嗎？\n"
                                "按下後就無法復原。", "warn", wrap=True, xalign=0, margin_top=40),
                  row, back=self.install_page)
        cancel.grab_focus()

    def install(self, target):
        self.installing = True
        self.live = None
        self.stop_camera()
        title = label("正在安裝 Phosphor", "title", xalign=0)
        state = label("正在準備…", "state", wrap=True, xalign=0)
        bar = Gtk.ProgressBar()
        card = box(gap=48, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        card.set_size_request(1500, -1)
        for w in (title, bar, state, label("請不要關機、拔掉電源或隨身碟。", "dim", xalign=0)):
            card.append(w)
        self.win.set_child(card)

        def work():
            # 把確認過的硬碟識別碼交給安裝程式，和實際的不同就不會動手
            core.write_line(os.path.join(os.environ["XDG_RUNTIME_DIR"], "surface-install"), target["id"])
            return core.run(["systemctl", "--no-ask-password", "start", "surface-install.service"], timeout=None)

        def watch():
            if self.installing:
                part, text = core.install_progress(core.read_line(core.INSTALL_STATUS))
                if part is not None and part < 1:
                    bar.set_fraction(part)
                    state.set_label(f"{text}（{part:.0%}）")
            return self.installing

        def done(result):
            part, text = core.install_progress(core.read_line(core.INSTALL_STATUS))
            card.remove(card.get_last_child())
            if result[0] and part == 1:
                title.set_label("安裝完成")
                bar.set_fraction(1)
                state.set_label("按「關機」，等螢幕全黑後拔掉隨身碟，再按電源鍵開機。之後就不需要隨身碟了，但請留著，以後更新或修復會用到。")
                last = button("關機", lambda: self.background(lambda: core.run(["systemctl", "poweroff"]), lambda _: None), "main", "go")
            else:
                self.installing = False   # 成功時不放開，免得自動連線蓋掉說明
                title.set_label("沒有安裝成功")
                state.set_label(text if part is None and text else result[1][-300:] or "安裝程式沒有回應。")
                last = button("返回", self.home, "choice")
            card.append(last)
            last.grab_focus()
        GLib.timeout_add_seconds(1, watch)
        self.background(work, done)

    def power_popup(self):
        """疊在主畫面上的彈窗。點旁邊、按取消或按電源鍵都會關閉。"""
        home = self.win.get_child()
        shade = box()
        shade.add_css_class("shade")
        card = box(gap=28, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        card.add_css_class("popup")
        card.set_size_request(880, -1)

        def close():
            if card.has_css_class("leaving"):   # 淡出時又按了一次
                return
            self.popup = False

            def gone():
                home.remove_overlay(card)
                home.remove_overlay(shade)
                return False
            for w in (card, shade):
                w.add_css_class("leaving")
                w.set_can_target(False)         # 淡出時就能按到後面的主畫面
            if self.motion:
                GLib.timeout_add(140, gone)
            else:
                gone()

        def leave(verb, text):
            busy = core.disk_busy(core.read_line(core.DISK_STATUS))[1]
            if busy and not note.get_label():   # 第一次按只提醒，再按一次才執行
                note.set_label(busy + "。請先在主電腦存檔並關閉，沒存完的內容可能會遺失。")
                note.set_visible(True)
                buttons[0].set_label("仍要關機")
                buttons[1].set_label("仍要重新開機")
                self.win.set_focus(cancel)
                return
            for b in buttons:
                b.set_sensitive(False)
            title.set_label(text)
            self.background(lambda: core.run(["systemctl", verb]), lambda r: None if r[0] else close())

        title = label("電源", "title", xalign=0)
        note = label("", "warn", wrap=True, xalign=0, max_width_chars=20, visible=False)
        cancel = button("取消", close, "choice")
        buttons = [button("關機", lambda: leave("poweroff", "正在關機…"), "choice", "danger"),
                   button("重新開機", lambda: leave("reboot", "正在重新開機…"), "choice"), cancel]
        for w in (title, note, *buttons):
            card.append(w)
        tap = Gtk.GestureClick()
        tap.connect("released", lambda *_: close())
        shade.add_controller(tap)
        home.add_overlay(shade)
        home.add_overlay(card)
        self.popup = True
        self.win.set_focus(cancel)
