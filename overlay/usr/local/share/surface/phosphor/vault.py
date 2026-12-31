"""開機 PIN 與加密：輸入 PIN 的畫面、第一次設定、變更 PIN 和復原金鑰。真正的加密由 surface-vault 執行。"""
import os

from gi.repository import Gdk, GLib, Gtk

from . import core
from .widgets import ART, box, button, key, label, switch


class Vault:
    def needs_pin(self):
        return self.locked or core.vault_state() == "locked"

    def lock(self):
        """熄屏時鎖上畫面。加密區維持打開，主電腦的網路磁碟機和自動連線照常；離開串流後要輸入 PIN。"""
        if core.vault_state() == "open" and core.read_line(core.LOCK_FILE) != "off":
            self.locked = True
            core.write_line(core.LOCKED_FILE, "1")   # 主畫面重新啟動後也要繼續鎖著

    def unlocked(self):
        first = not self.locked      # 開機後第一次：設定剛剛才讀得到
        self.locked = False
        if os.path.exists(core.LOCKED_FILE):
            os.remove(core.LOCKED_FILE)
        if first:
            self.set_motion(core.read_line(core.MOTION_FILE) != "off")

            def restore():
                core.run(["surface-brightness", "restore"])
                core.run(["systemctl", "--user", "try-restart", "wireplumber.service"])
                if core.read_line(core.SHARE_FILE) == "on":
                    core.run(["systemctl", "--user", "start", "surface-camera-share.service"])
            self.background(restore, lambda _: None)
        elif self.mode() == "browser":       # 熄屏前開著瀏覽器或終端機，解鎖後回到那裡
            place = "4" if self.kind == "terminal" else "3"
            self.background(lambda: core.run(["swaymsg", "-q", "workspace number " + place]), lambda _: None)
        self.trail = []
        self.home()

    def pad(self, note, accept, letters=False, length=(6, 12), done="確定"):
        """自己的數字鍵盤（復原金鑰用字母）。不用輸入框，懸浮鍵盤才不會跳出來。accept(文字, 回覆)，回覆(說明, 等待秒數) 會清掉輸入。"""
        state = {"text": "", "busy": False}
        area = box(gap=44, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True)
        msg = label(note, "state", wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=48)
        shown = label("", "pin")

        def show():
            text = state["text"]
            shown.set_label("-".join(text[i:i + 4] for i in range(0, len(text), 4)) if letters else "●" * len(text))
            ready = length[0] <= len(text) <= length[1] and not state["busy"]
            (ok.remove_css_class if ready else ok.add_css_class)("off")

        def add(ch):
            if not state["busy"] and len(state["text"]) < length[1]:
                state["text"] += ch
                show()

        def erase():
            if not state["busy"]:
                state["text"] = state["text"][:-1]
                show()

        def reply(text, wait=0):
            state.update(text="", busy=wait > 0)
            msg.set_label(f"{text}（{wait} 秒）" if wait else text)
            show()
            if wait and area.get_root():
                GLib.timeout_add(1000, lambda: (area.get_root() and reply(text if wait > 1 else "可以再試了。", wait - 1), False)[1])

        def finish():
            if not state["busy"] and length[0] <= len(state["text"]) <= length[1]:
                state["busy"] = True
                show()
                msg.set_label("正在確認…")
                accept(state["text"], reply)

        grid = Gtk.Grid(column_homogeneous=True, row_homogeneous=True, column_spacing=18, row_spacing=18, halign=Gtk.Align.CENTER)
        across = 8 if letters else 3
        keys = core.KEY_LETTERS if letters else "123456789"
        for i, ch in enumerate(keys):
            grid.attach(key(ch, lambda ch=ch: add(ch), "pad"), i % across, i // across, 1, 1)
        ok = key(done, finish, "main", "pad", on_release=True)
        remove = key("刪除", erase, "word", "pad", repeat=True)
        if letters:
            grid.attach(remove, 7, 3, 1, 1)
            grid.attach(ok, 0, 4, 8, 1)
        else:
            for x, w in enumerate((remove, key("0", lambda: add("0"), "pad"), ok)):
                grid.attach(w, x, 3, 1, 1)

        def typed(_, value, *__):       # 接了實體鍵盤也能輸入
            name = (Gdk.keyval_name(value) or "").replace("KP_", "")
            if name in ("Return", "Enter"):
                finish()
            elif name == "BackSpace":
                erase()
            elif len(name) == 1 and name.lower() in (core.KEY_LETTERS if letters else "0123456789"):
                add(name.lower())
            else:
                return False
            return True
        keyboard = Gtk.EventControllerKey()
        keyboard.connect("key-pressed", typed)
        area.set_focusable(True)
        area.add_controller(keyboard)
        for w in (msg, shown, grid):
            area.append(w)
        show()
        return area

    def lock_page(self):
        """開機或熄屏後要輸入 PIN。這時只能解鎖、復原或關機。"""
        self.live, self.popup, self.up = None, False, self.home
        self.stop_camera()

        def accept(pin, reply):
            def done(answer):
                if answer.get("ok"):
                    self.unlocked()
                else:
                    reply(answer.get("text") or "無法解鎖，請再試一次。", answer.get("wait", 0))
            self.background(lambda: core.vault_ask("verify" if self.locked else "unlock", pin=pin), done)
        pad = self.pad("輸入 PIN 解鎖", accept, done="解鎖")
        top = box(False, margin_top=88, margin_start=112, margin_end=88)
        logo = Gtk.Picture.new_for_filename(ART + "logo.png")
        logo.set_can_shrink(False)
        logo.set_valign(Gtk.Align.CENTER)
        top.append(logo)
        top.append(box(hexpand=True))
        off = button("", self.power_popup, "icon")
        off.set_tooltip_text("電源")
        picture = Gtk.Picture.new_for_filename(ART + "power.png")
        picture.set_can_shrink(False)
        picture.set_halign(Gtk.Align.CENTER)
        picture.set_valign(Gtk.Align.CENTER)
        off.set_child(picture)
        top.append(off)
        page = box(gap=0)
        page.append(top)
        page.append(pad)
        page.append(box(False, halign=Gtk.Align.CENTER, margin_bottom=88))
        page.get_last_child().append(button("忘記 PIN", self.recover_page, "back"))
        self.trail = []
        self.enter("鎖定", page)
        self.win.set_child(Gtk.Overlay(child=page))
        pad.grab_focus()

    def pad_page(self, title, note, accept, back, **options):
        pad = self.pad(note, accept, **options)
        self.page(title, pad, back=back)
        pad.grab_focus()

    def choose_pin(self, title, use, back, note="設定 6 到 12 個數字的 PIN，不要用生日或電話"):
        """輸入兩次新的 PIN，再呼叫 use(pin, 回覆)。"""
        def first(pin, reply):
            weak = core.weak_pin(pin)
            if weak:
                return reply(weak)
            self.pad_page(title, "再輸入一次，確認沒有打錯", lambda again, answer: use(pin, answer) if again == pin
                          else self.choose_pin(title, use, back, "兩次輸入的不一樣，請重新設定"), back=back)
        self.pad_page(title, note, first, back=back)

    def recover_page(self):
        def accept(text, reply):
            def use(pin, answer):
                def done(got):
                    if got.get("ok"):
                        self.unlocked()
                    elif got.get("wrong") or got.get("wait"):
                        self.recover_page()
                    else:
                        answer(got.get("text") or "無法復原，請再試一次。")
                self.background(lambda: core.vault_ask("recover", key=text, pin=pin), done)
            self.choose_pin("設定新的 PIN", use, self.recover_page)
        self.pad_page("使用復原金鑰", "輸入設定時抄下的 24 個字，接著會請你設定新的 PIN", accept, self.home, letters=True, length=(24, 24), done="下一步")

    def change_page(self):
        def accept(old, reply):
            def checked(got):
                if not got.get("ok"):
                    return reply(got.get("text") or "請再試一次。", got.get("wait", 0))

                def use(pin, answer):
                    def done(got):
                        if got.get("ok"):
                            self.settings_page()
                        else:
                            answer(got.get("text") or "沒有變更，請再試一次。", got.get("wait", 0))
                    self.background(lambda: core.vault_ask("change", pin=old, new=pin), done)
                self.choose_pin("設定新的 PIN", use, self.settings_page)
            self.background(lambda: core.vault_ask("verify", pin=old), checked)
        self.pad_page("變更 PIN", "輸入現在的 PIN", accept, self.settings_page)

    def vault_bar(self):
        """菜單裡的一列。只有安裝在內建硬碟的系統才有。"""
        bar = box(False)
        bar.add_css_class("bar")
        if core.vault_state() == "off":
            bar.append(label("個人資料沒有加密，遺失時可能被讀取", "state", xalign=0, hexpand=True))
            bar.append(button("設定 PIN 與加密", self.vault_page, "main"))
        else:
            bar.append(label("已加密，每次開機要輸入 PIN", "state", xalign=0, hexpand=True))
            bar.append(switch("熄屏後也要 PIN", core.read_line(core.LOCK_FILE) != "off",
                              lambda on: core.write_line(core.LOCK_FILE, "on" if on else "off")))
            bar.append(button("變更 PIN", self.change_page))
        return bar

    def vault_page(self):
        state = label("正在檢查…", "state", wrap=True, xalign=0)
        area = box(gap=36, margin_top=40)
        area.append(state)
        self.page("開機 PIN 與加密", area, back=self.settings_page)

        def done(got):
            if not area.get_root():
                return
            if not got.get("ok") or not got["tpm"] or not got["room"]:
                state.set_label(got.get("text") or ("內建硬碟沒有足夠的空間。" if got.get("tpm") else
                                "找不到安全晶片（TPM）。請關機後按住音量加再開機，在 Security 打開它。"))
                return
            state.set_label("加密的範圍：資料碟、下載的檔案、Wi-Fi 密碼、主電腦的配對，以及瀏覽器的登入狀態。\n"
                            "設定後，每次開機都要輸入 PIN。忘記時可以用復原金鑰；兩個都遺失，資料就救不回來。\n"
                            "需要幾分鐘，請接上電源，過程中不要關機。")
            go = button("設定 PIN", lambda: self.choose_pin("設定 PIN", lambda pin, reply: self.vault_key(pin, bool(got["files"]), reply), self.vault_page), "main", "go")
            if got["files"]:
                area.append(label(f"資料碟裡有 {got['files']} 個檔案（{core.files.size_text(got['size'])}），加密時會全部刪除，請先搬到主電腦。", "warn", wrap=True, xalign=0))
                b = Gtk.ToggleButton(focus_on_click=False)
                b.add_css_class("option")
                line = box(False)
                line.append(label("需要的檔案都已經搬走，可以刪除", xalign=0, hexpand=True))
                mark = label("按一下確認", "note")
                line.append(mark)
                b.set_child(line)
                go.set_sensitive(False)

                def toggled(w):
                    mark.set_label("✓ 已確認" if w.get_active() else "按一下確認")
                    go.set_sensitive(w.get_active())
                b.connect("toggled", toggled)
                area.append(b)
            area.append(go)
            go.grab_focus()
        self.background(lambda: core.vault_ask("info"), done)

    def vault_key(self, pin, erase, reply):
        """顯示復原金鑰，並確認使用者真的抄下來了。"""
        def show(code):
            groups = [code[i:i + 4] for i in range(0, len(code), 4)]
            grid = Gtk.Grid(column_homogeneous=True, column_spacing=36, row_spacing=36, halign=Gtk.Align.CENTER, margin_top=40, margin_bottom=40)
            for i, text in enumerate(groups):
                grid.attach(label(text, "code"), i % 3, i // 3, 1, 1)
            go = button("我抄好了", confirm, "main", "go")
            self.page("復原金鑰", label("請照順序抄在紙上，或用手機拍下來。它不會再顯示，也不要只存在這台 Surface。\n"
                                    "忘記 PIN 或安全晶片被重設時，只能靠它打開資料。", "state", wrap=True, xalign=0),
                      grid, go, back=self.vault_page)
            go.grab_focus()

        def confirm():
            def check(text, answer):
                if text == code[0][-4:]:
                    self.encrypt(pin, code[0], erase)
                else:
                    answer("和復原金鑰的最後 4 個字不同，請再看一次。")
            self.pad_page("確認復原金鑰", "輸入復原金鑰的最後 4 個字，接著就會開始加密", check, lambda: show(code[0]), letters=True, length=(4, 4), done="開始加密")
        code = [""]

        def got(answer):
            if answer.get("ok"):
                code[0] = answer["key"]
                show(code[0])
            else:
                reply(answer.get("text") or "無法產生復原金鑰。")
        self.background(lambda: core.vault_ask("key"), got)

    def encrypt(self, pin, code, erase):
        self.installing = True       # 過程中不熄屏、不連線、不能返回
        self.live = None
        self.stop_camera()
        title, state, bar = label("正在加密", "title", xalign=0), label("正在準備…", "state", wrap=True, xalign=0), Gtk.ProgressBar()
        card = box(gap=48, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        card.set_size_request(1500, -1)
        for w in (title, bar, state, label("請不要關機或拔掉電源。", "dim", xalign=0)):
            card.append(w)
        self.win.set_child(card)

        def watch():
            if self.installing:
                part, text = core.vault_progress(core.read_line(core.VAULT_STATUS))
                bar.set_fraction(part)
                if text:
                    state.set_label(f"{text}（{part:.0%}）")
            return self.installing

        def done(got):
            self.installing = False
            card.remove(card.get_last_child())
            on = core.vault_state() != "off"
            if got.get("ok"):
                bar.set_fraction(1)
                title.set_label("加密完成")
                state.set_label("下次開機起要輸入 PIN。請把復原金鑰收好，不要和 Surface 放在一起。\n"
                                "安裝用的隨身碟沒有加密，裡面仍有 Wi-Fi 密碼和配對資料，也請收好或清除。")
            else:
                title.set_label("加密還沒全部完成" if on else "沒有加密成功")
                state.set_label((got.get("text") or "加密程式沒有回應。") + (
                    "\n個人資料已經加密，但舊資料還沒清完；重新開機並解鎖後會自動接著清除。" if on else "\n個人資料沒有更動。"))
            last = button("完成" if got.get("ok") else "返回", self.home, "main", "go")
            card.append(last)
            last.grab_focus()
        GLib.timeout_add(500, watch)
        self.background(lambda: core.vault_ask("setup", pin=pin, key=code, erase=erase), done)
