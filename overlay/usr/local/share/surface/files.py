"""「檔案」頁的實際動作：列出、複製、移動、改名、刪除。不碰畫面，所以能直接測試。"""
import os
import shutil
import time

SHARED = "/srv/surface/files"          # 資料碟，主電腦看到的也是這裡
MEDIA = "/run/media/surface"           # 隨身碟，由 surface-usb 掛載
PART = ".複製中-"                      # 還沒複製完的檔案先用這個開頭，中斷時才不會誤認為完整
LIMIT = 500                            # 一次最多顯示幾個
# Firefox 能直接顯示或播放的種類
VIEWABLE = set("pdf png jpg jpeg gif webp avif bmp svg ico mp4 m4v webm ogv mp3 m4a ogg opus wav flac "
               "txt log html htm json xml".split())


class Problem(Exception):
    """可以直接給使用者看的錯誤。"""


def explain(e):
    """把系統錯誤換成看得懂的說明。"""
    import errno
    words = {errno.ENOSPC: "空間不足", errno.EACCES: "沒有權限", errno.EPERM: "沒有權限", errno.EROFS: "這個位置不能寫入",
             errno.ENOENT: "檔案已經不在了", errno.EIO: "讀寫失敗，隨身碟可能被拔掉了", errno.EBUSY: "檔案正在使用中",
             errno.EFBIG: "檔案太大，這支隨身碟的格式放不下", errno.ENAMETOOLONG: "名稱太長"}
    return words.get(e.errno) or e.strerror or str(e)


def places(home, shared=SHARED, media=MEDIA, ismount=os.path.ismount):
    """可以瀏覽的位置：[(名稱, 路徑)]。只列出更新系統後仍會保留的地方。"""
    out, local = [], os.path.join(home, "Downloads")
    if ismount(os.path.dirname(shared)) and os.path.isdir(shared):
        out.append(("資料碟", shared))
        if os.path.isdir(local) and os.listdir(local):
            out.append(("這台 Surface 的下載", local))
    else:
        os.makedirs(local, exist_ok=True)
        out.append(("下載", local))
    try:
        sticks = sorted(os.listdir(media))
    except OSError:
        sticks = []
    return out + [(f"隨身碟 {n}", os.path.join(media, n)) for n in sticks if ismount(os.path.join(media, n))]


def natural(name):
    """排序時讓「2」排在「10」前面。"""
    import re
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.casefold()) for p in re.split(r"(\d+)", name) if p]


def listing(folder, newest=False):
    """回傳 [(名稱, 是不是資料夾, 大小, 時間)]，資料夾在前。隱藏檔和沒複製完的不列。"""
    out = []
    try:
        with os.scandir(folder) as found:
            for e in found:
                if e.name.startswith("."):
                    continue
                try:
                    s = e.stat(follow_symlinks=False)
                    out.append((e.name, e.is_dir(follow_symlinks=False), s.st_size, s.st_mtime))
                except OSError:
                    continue
    except OSError as e:
        raise Problem(explain(e)) from None
    return sorted(out, key=lambda x: (not x[1], -x[3]) if newest else (not x[1], natural(x[0])))


def size_text(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n} B" if unit == "B" else f"{n:.1f} {unit}" if n < 10 else f"{n:.0f} {unit}"
        n /= 1024
    return ""


def free_text(path):
    try:
        return "剩 " + size_text(shutil.disk_usage(path).free)
    except OSError:
        return ""


def note(item):
    """清單右邊的說明。"""
    name, folder, size, changed = item
    day = time.strftime("%Y/%m/%d", time.localtime(changed))
    return day if folder else f"{size_text(size)}　{day}"


def viewable(name):
    return "." in name and name.rsplit(".", 1)[1].lower() in VIEWABLE


def valid_name(name):
    """Windows 也要能打開，所以用比較嚴格的規則。"""
    return (0 < len(name.encode()) <= 200 and not name.startswith(".") and name == name.strip() and not name.endswith(".")
            and not any(c in '\\/:*?"<>|' or ord(c) < 32 for c in name))


def free_name(folder, name):
    """已經有同名檔案時，加上 (2)、(3)…，不會蓋掉原本的。"""
    base, dot, end = name.rpartition(".")
    if not dot or not base:
        base, dot, end = name, "", ""
    new, n = name, 1
    while os.path.lexists(os.path.join(folder, new)):
        n += 1
        new = f"{base} ({n}){dot}{end}"
    return new


def rename(path, name):
    if not valid_name(name):
        raise Problem("這個名稱不能使用。")
    new = os.path.join(os.path.dirname(path), name)
    # 只改大小寫時，有些隨身碟會把新舊名稱當成同一個檔案
    if os.path.lexists(new) and not (os.path.exists(path) and os.path.exists(new) and os.path.samefile(path, new)):
        raise Problem("已經有同名的檔案。")
    try:
        os.rename(path, new)
    except OSError as e:
        raise Problem("無法重新命名：" + explain(e)) from None


def new_folder(folder, name):
    if not valid_name(name):
        raise Problem("這個名稱不能使用。")
    try:
        os.mkdir(os.path.join(folder, name))
    except FileExistsError:
        raise Problem("已經有同名的檔案。") from None
    except OSError as e:
        raise Problem("無法建立資料夾：" + explain(e)) from None


def is_folder(path):
    return os.path.isdir(path) and not os.path.islink(path)


def erase(path):
    if is_folder(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def delete(paths):
    for p in paths:
        try:
            erase(p)
        except OSError as e:
            raise Problem(f"無法刪除「{os.path.basename(p)}」：{explain(e)}") from None


def total(paths):
    n = 0
    for p in paths:
        if is_folder(p):
            for folder, _, names in os.walk(p):
                n += sum(os.lstat(os.path.join(folder, x)).st_size for x in names)
        else:
            n += os.lstat(p).st_size
    return n


class Transfer:
    """複製或移動。在背景執行 run()；done、size 是進度，cancel() 可以隨時停止。"""

    def __init__(self, paths, folder, move):
        self.paths, self.folder, self.move = list(paths), folder, move
        self.done, self.size, self.stopped = 0, 0, False

    def cancel(self):
        self.stopped = True

    def check(self):
        if self.stopped:
            raise Problem("已取消。")

    def file(self, old, new):
        if os.path.islink(old):
            os.symlink(os.readlink(old), new)
            return
        with open(old, "rb") as a, open(new, "wb") as b:
            while part := a.read(1 << 20):
                self.check()
                b.write(part)
                self.done += len(part)
            b.flush()
            os.fsync(b.fileno())      # 隨身碟拔掉前要真的寫進去
        shutil.copystat(old, new)

    def tree(self, old, new):
        if not is_folder(old):
            return self.file(old, new)
        os.mkdir(new)
        for name in sorted(os.listdir(old)):
            self.check()
            self.tree(os.path.join(old, name), os.path.join(new, name))
        shutil.copystat(old, new)

    def one(self, old):
        name = os.path.basename(old)
        target, here = os.path.realpath(self.folder), os.path.realpath(old)
        if is_folder(old) and (target + os.sep).startswith(here + os.sep):
            raise Problem(f"不能把「{name}」放進它自己裡面。")
        if self.move and os.path.dirname(here) == target:
            return                    # 已經在這裡
        new = os.path.join(self.folder, free_name(self.folder, name))
        if self.move and os.stat(self.folder).st_dev == os.lstat(old).st_dev:
            os.rename(old, new)
            return
        part = os.path.join(self.folder, PART + name)
        try:
            erase(part)
            self.tree(old, part)
            os.rename(part, new)
        except BaseException:
            try:
                erase(part)
            except OSError:
                pass
            raise
        if self.move:                 # 全部寫好之後才刪除原本的
            erase(old)

    def run(self):
        try:
            self.size = total(self.paths)
            same = all(os.lstat(p).st_dev == os.stat(self.folder).st_dev for p in self.paths)
            if not (self.move and same) and shutil.disk_usage(self.folder).free < self.size + (20 << 20):
                raise Problem(f"空間不足，需要 {size_text(self.size)}。")
            for p in self.paths:
                self.check()
                self.one(p)
        except OSError as e:
            raise Problem(("無法移動：" if self.move else "無法複製：") + explain(e)) from None
        except shutil.Error:
            raise Problem("有些檔案無法複製。") from None
