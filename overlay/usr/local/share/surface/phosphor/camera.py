"""鏡頭預覽。"""
import os
import time

from gi.repository import GLib, Gdk, Gtk

from . import core
from .widgets import CameraView, label, segments, switch


class Camera:
    # 鏡頭預覽：只有這一頁開著時才會拍攝，離開就停止。畫面只顯示，不儲存也不傳送
    def camera_page(self):
        picture = CameraView(overflow=Gtk.Overflow.HIDDEN)
        picture.add_css_class("viewfinder")
        note = label("正在啟動鏡頭…第一次使用會先從 Microsoft 下載 31 MB 的韌體。" if not os.path.exists(core.CAMERA_FIRMWARE)
                     else "正在啟動鏡頭…", "state", wrap=True, xalign=0, selectable=False)
        code, color = core.read_camera()
        cam = {"picture": picture, "note": note, "names": [], "index": core.CAMERA_CODES.index(code), "size": 0, "color": color,
                             "pipeline": None, "frames": 0, "since": 0, "pending": False, "tried": 0, "choices": {}}
        side = []
        for what, name, options in (("index", "鏡頭", ("前鏡頭", "後鏡頭")), ("size", "畫面大小", ["%d × %d" % s for s in core.CAMERA_SIZES]),
                                    ("color", "色彩", [n for n, _ in core.CAMERA_COLORS])):
            seg, cam["choices"][what] = segments(options, cam[what], lambda i, what=what: self.set_camera(what, i))
            side += [label(name, "head", xalign=0, margin_top=16 if side else 0), seg]
        share = switch("傳到主電腦", "主電腦打開鏡頭時才會拍攝", core.read_line(core.SHARE_FILE) == "on", self.share_camera)
        # 直放時影像是直的，所以高一點
        self.page("鏡頭", picture, note, side=side, foot=[share], shape=lambda tall: picture.set_size_request(-1, 1400 if tall else 868))
        self.camera = cam      # 換頁時會清掉，所以在 page 之後
        if os.path.exists(core.CAMERA_LIVE):
            note.set_label("主電腦正在使用鏡頭，所以不能預覽。先關掉主電腦上使用鏡頭的程式，或按「傳到主電腦」停止。")
            return

        def work():
            ok, out = core.run(["systemctl", "--no-ask-password", "start", "surface-camera.service"], timeout=240)
            if not ok:
                return f"驅動沒有載入。{out[-300:]}"
            try:
                import gi
                gi.require_version("Gst", "1.0")
                from gi.repository import Gst
                Gst.init(None)
                names = core.camera_names(Gst)
            except (ImportError, ValueError, GLib.Error) as e:
                return f"無法使用影像元件：{e}"
            cam["gst"] = Gst
            return names

        def done(result):
            if self.camera is not cam:
                return
            if isinstance(result, list) and result:
                cam["names"] = result
                for b, code in zip(cam["choices"]["index"], core.CAMERA_CODES):     # 找不到的就不能選
                    b.set_sensitive(any(code in n for n in result))
                self.start_camera()
                GLib.timeout_add(1000, self.watch_camera, cam)
            else:
                self.camera_failed(result or "找不到鏡頭。")
        self.background(work, done)

    def share_camera(self, on):
        core.write_line(core.SHARE_FILE, "on" if on else "off")
        self.background(lambda: core.run(["systemctl", "--user", "start" if on else "stop",
                                     "surface-camera-share.service"]), lambda _: None)

    def camera_failed(self, text):
        text += "".join("\n\n" + part for part in (core.log_tail(core.LIBCAMERA_LOG, 8), core.log_tail(core.CAMERA_LOG, 16)) if part)
        self.camera["note"].set_label(text)

    def start_camera(self):
        cam, Gst = self.camera, self.camera["gst"]
        self.stop_pipeline(cam)
        source = Gst.ElementFactory.make("libcamerasrc")
        name = self.camera_name(cam)
        source.set_property("camera-name", name)
        cam["source"] = source
        self.color_camera(cam)
        settle = core.Settle()       # 先留著上一個畫面，等新的亮度穩定再換，才不會閃
        cam.update(frames=0, shown=0, settle=settle, since=time.monotonic(), pending=False, picked=time.monotonic())
        run_id = cam["run"] = object()

        def show(w, h, data):
            if self.camera is cam and cam["run"] is run_id:
                cam["picture"].set_frame(Gdk.MemoryTexture.new(
                    w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(data), w * 4), "CAMF" in name, self.turned())
                cam["actual"] = (w, h)
            cam["pending"] = False

        def frame(w, h, data):
            cam["frames"] += 1
            if settle.ready(data, time.monotonic()) and not cam["pending"]:  # 畫面還沒畫完就跳過這一張
                cam["pending"] = True
                GLib.idle_add(lambda: (show(w, h, data), False)[1])
        cam["pipeline"] = core.camera_pipeline(Gst, source, core.CAMERA_SIZES[cam["size"]], frame)
        cam["pipeline"].set_state(Gst.State.PLAYING)

    def color_camera(self, cam):
        """套用色彩。拍攝中也能直接改，不必重新啟動鏡頭。"""
        if cam["source"].find_property("saturation"):
            cam["source"].set_property("saturation", core.CAMERA_COLORS[cam["color"]][1])

    def watch_camera(self, cam):
        """每秒更新張數；出錯或 8 秒沒有畫面就換下一個大小，都試過才算失敗。"""
        if self.camera is not cam:
            return False
        if not cam["pipeline"]:
            return True
        Gst, now = cam["gst"], time.monotonic()
        message = cam["pipeline"].get_bus().pop_filtered(Gst.MessageType.ERROR)
        if message or (not cam["frames"] and now - cam["picked"] > 8):
            reason = message.parse_error()[0].message if message else "8 秒內沒有收到畫面"
            cam["tried"] += 1
            cam["reasons"] = cam.get("reasons", [])[-1:] + ["%d × %d：%s" % (*core.CAMERA_SIZES[cam["size"]], reason)]
            if cam["tried"] < len(core.CAMERA_SIZES):
                cam["size"] = (cam["size"] + 1) % len(core.CAMERA_SIZES)
                self.start_camera()
                cam["choices"]["size"][cam["size"]].set_active(True)
            else:
                self.stop_pipeline(cam)
                self.camera_failed("鏡頭沒有畫面\n" + "\n".join(cam["reasons"]))
        elif cam["frames"] and cam["settle"].done:
            cam["tried"] = 0
            rate = (cam["frames"] - cam["shown"]) / max(now - cam["since"], .1)
            cam["shown"], cam["since"] = cam["frames"], now
            w, h = cam.get("actual", (0, 0))
            mirror = "　預覽像照鏡子，傳出去的方向是正常的" if "CAMF" in self.camera_name(cam) else ""
            cam["note"].set_label(f"實際 {w} × {h}　每秒 {rate:.0f} 張{mirror}")
        return True

    def camera_name(self, cam):
        return next((n for n in cam["names"] if core.CAMERA_CODES[cam["index"]] in n), cam["names"][0])

    def turned(self):
        """螢幕轉了幾度。"""
        way = core.read_line(core.TURN_FILE)
        return int(way) if self.tall and way.isdigit() else 0

    def set_camera(self, what, i):
        cam = self.camera
        if not cam or cam[what] == i:      # 自動換大小時，按鈕也會跟著切換
            return
        cam[what] = i
        core.write_line(core.CAMERA_FILE, f"{core.CAMERA_CODES[cam['index']]} {cam['color']}")
        if what == "color" and cam["pipeline"]:
            self.color_camera(cam)
        elif cam["names"]:
            cam["tried"] = 0
            cam["note"].set_label("正在切換…")
            self.start_camera()

    def stop_pipeline(self, cam):
        if cam["pipeline"]:
            cam["pipeline"].set_state(cam["gst"].State.NULL)
            cam["pipeline"] = None

    def stop_camera(self):
        """離開頁面時呼叫：停止鏡頭、自我檢查和陪伴模式的畫面，也收起懸浮鍵盤。"""
        self.mate_gone()
        self.checking = None
        if self.keyboard:
            self.keyboard.terminate()
            self.background(self.keyboard.wait, lambda _: None)
            self.keyboard = None
        cam, self.camera = self.camera, None
        if cam:
            self.stop_pipeline(cam)
