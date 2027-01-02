"""系統檢查與更新、安裝到內建硬碟、電源。"""
import os
import time

from gi.repository import GLib, Gtk, Pango

from . import core
from .widgets import box, button, card, confirm, grid, label, pair, switch


class System:
    # 檢查與電源
    def check_page(self):
        summary = label("檢查中…", "state")
        area = box(gap=36)
        version = core.read_line("/etc/phosphor-version") or "?"
        info = label("", "state", xalign=0, wrap=True)
        side, foot = [label("Phosphor", "state", xalign=0), label("版本 " + version, "big", xalign=0), info], []
        if os.path.exists(core.INSTALLED):
            side.append(switch("自動更新", "背景下載，按了才套用", core.read_line(core.UPDATE_FILE) != "off",
                               lambda on: core.write_line(core.UPDATE_FILE, "on" if on else "off")))
            start = lambda: self.background(
                lambda: core.run(["systemctl", "--no-ask-password", "start", "surface-update.service"], timeout=None), lambda _: None)
            action = button("檢查更新", start, "go")
            restart = button("重新開機並更新", lambda: self.apply_update(info), "main", "go")
            restart.set_visible(False)
            foot = [action, restart]

            def show():
                if not info.get_root():
                    return False
                state, text = core.update_text(core.read_line(core.UPDATE_STATUS), core.read_line(core.UPDATE_STATE + "failed"),
                                          core.read_line(core.UPDATE_STATE + "ready"))
                if time.monotonic() > self.asked:   # 不要蓋掉「檔案使用中」的提醒
                    info.set_label(text)
                action.set_sensitive(state not in ("checking", "downloading", "preparing"))
                action.set_visible(state != "ready")
                restart.set_visible(state == "ready")
                return True
            GLib.timeout_add_seconds(1, show)
        else:
            info.set_label("正在從隨身碟執行，內建硬碟不會被更動。")
            action = button("安裝到這台 Surface…", self.install_page, "go")
            foot = [action]
        streams = core.read_streams()[-6:]
        if streams:
            area.append(label("最近的串流", "head", xalign=0))
            area.append(grid(*(card(*core.stream_text(r)) for r in reversed(streams))))
        tip = label("鏡頭和觸控要在這台 Surface 上檢查。", "state", xalign=0, wrap=True, margin_top=24)

        def report():
            save.set_sensitive(False)
            tip.set_label("正在整理紀錄…")
            self.background(core.save_report, lambda r: (tip.set_label(r[1]), save.set_sensitive(True)))

        def terminal():
            self.home()
            self.session("terminal")
        checked = core.read_selftest()
        if checked and checked["version"] == version:
            bad = sum(not ok for ok, _, _ in checked["items"])
            tip.set_label(f"自我檢查：{bad} 項有問題" if bad else "自我檢查：全部正常")
        save = button("存下回報", report)
        self.page("系統檢查", area, note=summary, side=side,
                  foot=[tip, pair(button("自我檢查", self.selfcheck_page), save, button("終端機", terminal)), *foot])
        action.grab_focus()

        def done(result):
            items = core.parse_check(result[1])
            bad = sum(state == "bad" for state, _, _ in items)
            summary.set_label(f"{bad} 項需要注意" if bad else "全部正常" if items else "無法檢查")
            if not items:
                area.append(label(result[1][-300:] or "檢查程式沒有回應。", "warn", xalign=0, wrap=True))
            # 有問題的排在最前面
            results = grid(*(card(name, note, state) for state, name, note in sorted(items, key=lambda i: i[0] != "bad")))
            area.prepend(results)
        self.background(lambda: core.run(["surface-check"]), done)

    # 安裝到內建硬碟。會清空硬碟，所以要勾選兩項、再到下一頁確認
    def install_page(self):
        state = label("正在檢查內建硬碟…", "state", wrap=True, xalign=0)
        area, side, foot = box(gap=36), box(gap=16), box()
        area.append(state)
        self.page("安裝到這台 Surface", area, back=self.check_page, side=[side], foot=[foot])

        def done(result):
            if not area.get_root():
                return
            target = core.install_target(result[1]) if result[0] else None
            if not target:
                state.set_label(result[1] or "無法檢查內建硬碟。")
                return
            for w in (label("內建硬碟", "state", xalign=0), label(target["model"], "big", wrap=True, xalign=0),
                      label(f"{target['gb']} GB\n目前內容：{target['content']}", "state", wrap=True, xalign=0)):
                side.append(w)
            area.remove(state)
            area.append(label("整個內建硬碟會被清空，包括 Windows 和裡面所有檔案，無法復原。", "warn", wrap=True, xalign=0))
            area.append(grid(card("搬過去的內容", "系統、Wi-Fi、配對和設定"), card("隨身碟", "不會改動"),
                             card("空間分配", "系統 8 GB，其餘是資料碟"), card("需要幾分鐘", "請接上電源，不要拔隨身碟")))
            area.append(label("確認這兩件事才能繼續", "head", xalign=0, margin_top=24))
            checks = [confirm(text, lambda: go.set_sensitive(all(c.get_active() for c in checks))) for text in (
                "Surface 上要保留的檔案都已經備份", "已做好 Windows 復原隨身碟，或確定不再需要 Windows")]
            area.append(grid(*checks))
            go = button("下一步", lambda: self.install_confirm(target), "danger", "go")
            go.set_sensitive(False)
            foot.append(go)
            checks[0].grab_focus()
        self.background(lambda: core.run(["/usr/local/sbin/surface-install", "info"]), done)

    def install_confirm(self, target):
        cancel = button("取消", self.home)
        self.dialog(label("最後確認", "title", xalign=0),
                    label(f"要清空 {target['model']}（{target['gb']} GB，{target['content']}）並安裝 Phosphor 嗎？\n按下後就無法復原。",
                          "warn", wrap=True, xalign=0),
                    pair(cancel, button("清空並安裝", lambda: self.install(target), "danger")))
        cancel.grab_focus()

    def install(self, target):
        self.installing = True
        title = label("正在安裝 Phosphor", "title", xalign=0)
        state = label("正在準備…", "state", wrap=True, xalign=0)
        bar = Gtk.ProgressBar()
        card = self.dialog(title, bar, state, label("請不要關機、拔掉電源或隨身碟。", "dim", xalign=0))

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
                last = button("關機", lambda: self.background(lambda: core.run(["systemctl", "poweroff"]), lambda _: None), "main")
            else:
                self.installing = False   # 成功時不放開，免得自動連線蓋掉說明
                title.set_label("沒有安裝成功")
                state.set_label(text if part is None and text else result[1][-300:] or "安裝程式沒有回應。")
                last = button("返回", self.home)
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
        cancel = button("取消", close)
        buttons = [button("關機", lambda: leave("poweroff", "正在關機…"), "danger"),
                   button("重新開機", lambda: leave("reboot", "正在重新開機…")), cancel]
        for w in (title, note, *buttons):
            card.append(w)
        tap = Gtk.GestureClick()
        tap.connect("released", lambda *_: close())
        shade.add_controller(tap)
        home.add_overlay(shade)
        home.add_overlay(card)
        self.popup = True
        self.win.set_focus(cancel)
