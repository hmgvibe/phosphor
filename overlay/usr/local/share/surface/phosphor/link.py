"""連線：自動連線、熄屏、喚醒，以及執行 surface-session。"""
import os
import time

from . import core
from .widgets import box


class Link:
    def mode(self):
        if not self.busy:
            return None
        if self.kind in ("browser", "terminal"):
            return "browser"
        return "stream" if self.kind == "pair" or os.path.exists(core.CLI_FILE) else "gui"

    def idle(self):
        """多久沒有操作。用單調時鐘，開機後校時不會影響。"""
        if not os.path.exists(core.IDLE_FILE):
            self.idle_since = None
            return 0
        if self.idle_since is None:
            self.idle_since = time.monotonic()
        return time.monotonic() - self.idle_since + 5

    def watch(self):
        """每 5 秒看一次主電腦和串流，決定要連線、熄屏還是收掉斷掉的串流。"""
        mode = self.mode()
        if mode == "stream":
            self.decide(True)
            state = core.stream_state()
            if self.dark and state == "ok":   # 熄屏時試著連線，有畫面了才亮屏
                self.dark = self.auto.blank = False
                self.background(lambda: core.run(["surface-brightness", "on"]), lambda _: None)
            late = state == "starting" and time.monotonic() - self.started_at > core.Auto.START_LIMIT
            if self.kind == "stream" and not self.lost and (state == "lost" or late):
                self.lost = True
                self.background(lambda: core.run(["surface-session", "stop"]), lambda _: None)
        elif not self.probing:
            self.probing = True
            host = core.read_line(core.HOST_FILE)

            def done(online):
                self.probing = False
                self.decide(online)
            self.background(lambda: bool(host) and core.host_online(host), done)

    def decide(self, online):
        if self.installing:
            return
        idle = self.idle()
        free = not self.camera and idle >= (5 if self.live and not self.popup else 60)  # 在其他頁面或彈窗操作時不要打斷
        mate = core.companion()       # 陪伴模式要配對過，而且不必先輸入 PIN，才自動進入
        action = self.auto.step(time.monotonic(), online, idle, self.mode() or self.mate_mode(),
                                core.read_line(core.AUTO_FILE) != "off" and (not mate or bool(self.peer.known()) and not self.needs_pin()), free)
        if action == "blank":
            self.darken()
        elif self.mode() == "browser" and action:
            self.background(lambda: core.run(["surface-brightness", "on"]), lambda _: None)
        elif mate and action in ("connect", "try"):
            self.auto.blank = False
            self.background(lambda: core.run(["surface-brightness", "on"]), lambda _: None)
            self.mate_page()
        elif action == "try":
            self.dark = True
            self.session("stream", core.read_quality(), auto=True)
        elif action:
            self.background(lambda: core.run(["surface-brightness", "on"]), lambda _: None)
            if not self.live:
                (self.mate_page if self.mated else self.home)()
            if action == "connect":
                self.session("stream", core.read_quality(), auto=True)
            else:
                self.decide(online)  # 喚醒後主電腦在線就直接連線
        self.show_host()

    def darken(self):
        """熄屏。"""
        if self.mode() == "browser":   # 瀏覽器開著：只關背光，不關閉它；播影片時不會走到這裡
            self.lock()
            if self.locked:      # 用鎖定畫面蓋住；解鎖後再回到原本的地方
                self.home()
                self.background(lambda: core.run(["swaymsg", "-q", "workspace number 1"]), lambda _: None)
        else:
            if self.busy:
                self.lost = True
                self.background(lambda: core.run(["surface-session", "stop"]), lambda _: None)
            self.lock()
            self.live = None
            self.stop_camera()
            self.trail = []
            self.root(box())  # 全黑而且沒有按鈕，喚醒時不會誤觸
        self.background(lambda: core.run(["surface-brightness", "off"]), lambda _: None)

    def power_key(self):
        """在主畫面或輸入 PIN 的畫面熄屏；在其他頁面或彈窗先回到主畫面。"""
        def resting():
            return not self.popup and not self.auto.blank and (
                self.live and not self.busy or self.trail[-1:] == ["鎖定"] and self.mode() in (None, "browser"))
        if self.installing or self.auto.blank:   # 熄屏時按鍵，由 tick 亮屏
            return
        if not resting():
            self.home()
            return

        def done(ready):
            if ready and resting():
                self.auto.rest()
                self.darken()
        self.background(core.sleep_now, done)

    def show_host(self):
        if self.live and "dot" in self.live and self.auto.since is not None:
            on = self.auto.online
            (self.live["dot"].add_css_class if on else self.live["dot"].remove_css_class)("on")
            self.live["state"].set_label("已就緒" if on else "找不到主電腦")

    def tick(self):
        self.beat += 1
        self.mate_second()
        if self.beat % 15 == 0:
            self.check_battery()
        if self.installing:
            return True
        idle = self.idle()
        if self.auto.blank and idle < 5:
            self.decide(self.auto.online)
        elif self.beat % 5 == 0:
            self.watch()
        self.show_clock()
        self.follow()
        if self.live and self.beat % 3 == 0:
            self.show_notice()
        return True

    def poll(self):
        """在背景更新 Wi-Fi 和電池狀態。"""
        live = self.live
        if live and not self.busy:
            def work():
                ok, out = core.run(["nmcli", "-t", "-f", "IN-USE,SIGNAL,FREQ,SECURITY,SSID",
                               "device", "wifi", "list", "--rescan", "no"], timeout=10)
                return (core.wifi_text(core.parse_wifi(out)) if ok else "無法讀取",
                        core.read_battery())

            def done(result):
                if self.live is not live:  # 已經離開這一頁
                    return
                wifi, battery = result
                self.wifi_now = wifi
                self.show_wifi()
                live["battery"].set_visible(bool(battery))   # 沒有電池就不顯示
                live["battery"].get_child().set_label(core.battery_text(battery))
                low = battery and battery[0] <= core.BatteryAlert.LEVELS[0] and battery[1] == "Discharging"
                (live["battery"].add_css_class if low else live["battery"].remove_css_class)("low")
                live["camera"].set_visible(os.path.exists(core.CAMERA_LIVE))
                self.show_notice()
            self.background(work, done)
        return True

    def session(self, *args, auto=False):
        if not auto:
            self.auto.started()
        self.kind, self.lost, self.started_at = args[0], False, time.monotonic()
        try:
            os.remove(core.MANUAL_FILE)
        except OSError:
            pass
        quality = args[1] if args[0] == "stream" else None
        self.say({"browser": "正在打開瀏覽器…", "terminal": "正在打開終端機…"}.get(args[0], "正在啟動…") + "短按電源鍵可以隨時返回")
        self.busy += 1

        def done(result):
            ok, out = result
            self.busy -= 1
            if self.busy:  # 換畫質時，新的連線已經接手
                return
            manual = os.path.exists(core.MANUAL_FILE)
            # 配對成功後接著自動連線；其他情況只有意外中斷才重試
            browser = self.kind in ("browser", "terminal")
            retry = ok if self.kind == "pair" else not manual and not browser and (
                self.lost or not ok or (self.kind == "stream" and core.stream_state() == "lost"))
            lasted = time.monotonic() - self.started_at
            self.auto.ended(time.monotonic(), lasted, retry)
            self.dark, record = False, None
            if quality:
                record = core.stream_record(core.log_tail(core.STATS_FILE, 40), quality, retry)
                if record:
                    core.save_stream(record)
            if self.live:
                if self.kind == "pair" and not ok:
                    text = f"配對沒有完成。{out[-120:]}"
                elif browser and not ok:
                    text = out[-120:] or "沒有正常結束，請再試一次。"
                elif self.kind == "stream" and retry:
                    text = "連線中斷，主電腦可用時會自動重試。" if self.auto.tries < core.Auto.TRIES \
                        else "連不上，每 5 分鐘會再試一次。也可以確認主電腦後按「連線」。"
                else:
                    text = core.stream_advice(record)
                self.say(text)
            self.poll()
        self.background(lambda: core.run(["surface-session", *args], timeout=None), done)
