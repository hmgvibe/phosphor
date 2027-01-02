"""假的 GTK：不需要畫面就能走過主畫面的頁面。測試用它抓名稱和流程的錯誤，tools/preview-ui.py 用它把真正的版面畫成網頁。"""
import itertools
import sys
import types

timers = {}
ids = itertools.count(1)


class Enum:
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return name


class Widget:
    top = False

    def __init__(self, **k):
        self.k, self.kids, self.handlers, self.css, self.parent = dict(k), [], {}, set(), None
        if k.get("child"):
            self.set_child(k["child"])

    def __getattr__(self, name):
        """沒有特別處理的 set_xxx 都記成屬性。"""
        if name.startswith("set_"):
            return lambda *v: self.k.__setitem__(name[4:], v[0] if len(v) == 1 else v)
        raise AttributeError(name)

    def connect(self, name, f, *a):
        self.handlers.setdefault(name, []).append((f, a))

    def emit(self, name, *x):
        for f, a in self.handlers.get(name, []):
            f(self, *x, *a)

    def append(self, child):
        self.kids.append(child)
        child.parent = self

    def prepend(self, child):
        self.kids.insert(0, child)
        child.parent = self

    def get_parent(self):
        return self.parent

    def set_child(self, child):
        self.kids = []
        self.append(child)

    def get_child(self):
        return self.kids[0] if self.kids else None

    def remove(self, child):
        self.kids.remove(child)
        child.parent = None

    def get_first_child(self):
        return self.kids[0] if self.kids else None

    def get_last_child(self):
        return self.kids[-1] if self.kids else None

    def attach(self, child, *cell):
        child.cell = cell
        self.append(child)

    def add_overlay(self, child):
        child.over = True
        self.append(child)

    remove_overlay = remove

    def add_named(self, child, name):
        child.name = name
        self.append(child)

    def add_controller(self, c):
        self.__dict__.setdefault("controllers", []).append(c)

    def set_group(self, other):
        self.group = other.group = getattr(other, "group", None) or [other]
        self.group.append(self)

    def get_root(self):
        w = self
        while w.parent:
            w = w.parent
        return w if w.top else None

    def add_css_class(self, name):
        self.css.add(name)

    def remove_css_class(self, name):
        self.css.discard(name)

    def has_css_class(self, name):
        return name in self.css

    def set_label(self, text):
        assert isinstance(text, str), text
        self.k["label"] = text

    def get_label(self):
        return self.k.get("label", "")

    def get_text(self):
        return self.k.get("text", "")

    def set_text(self, text, *_):
        self.k["text"] = text
        self.emit("changed")

    def get_property(self, name):
        return self.k.get(name.replace("-", "_"), "")

    def get_color(self):
        return types.SimpleNamespace(red=-1, green=-1, blue=-1, alpha=1)     # 預覽時換成網頁的 currentColor

    def queue_draw(self):
        pass

    def get_active(self):
        return self.k.get("active", False)

    def set_active(self, on):
        if bool(on) == bool(self.get_active()):
            return
        self.k["active"] = on
        for other in getattr(self, "group", []) if on else []:
            if other is not self and other.get_active():
                other.k["active"] = False
                other.emit("toggled")
        self.emit("toggled")

    def select_region(self, *_):
        pass

    def grab_focus(self):
        assert self.get_root(), "不在視窗裡就搶焦點"

    def walk(self):
        yield self
        for kid in self.kids:
            yield from kid.walk()

    def texts(self):
        return [w.get_label() for w in self.walk() if w.get_label()]

    def click(self, text):
        """按下文字是 text 的按鈕；開關和單選就切換它。"""
        found = [w for w in self.walk() if w.get_label() == text]
        assert found, (text, self.texts())
        w = found[0]
        while "clicked" not in w.handlers and "toggled" not in w.handlers:
            w = w.parent
        if "clicked" in w.handlers:
            w.emit("clicked")
        else:
            w.set_active(not w.get_active() or hasattr(w, "group"))


def module(name, **k):
    m = types.ModuleType(name)
    m.__dict__.update(k)
    return m


def add(ms, f, *a):
    timers[next(ids)] = (ms, f, a)
    return max(timers)


def tick():
    """每個計時器各跑一次。"""
    for i, (_, f, a) in list(timers.items()):
        if not f(*a):
            timers.pop(i, None)


def install():
    gtk, kinds = module("Gtk", **{n: Enum() for n in (
        "Orientation", "Align", "Justification", "Overflow", "PolicyType", "WrapMode", "ContentFit", "PropagationPhase", "PickFlags", "EventSequenceState")}), {}
    # 每種元件各有自己的類別，名稱和 GTK 一樣
    gtk.__getattr__ = lambda name: kinds.setdefault(name, type(name, (Widget,), dict.fromkeys(("new_for_filename", "new_from_file"), classmethod(lambda c, f: c(file=f)))))
    glib = module("GLib", timeout_add=add, timeout_add_seconds=lambda s, f, *a: add(s * 1000, f, *a),
                  idle_add=lambda f: f(), source_remove=lambda i: timers.pop(i, None), Error=type("Error", (Exception,), {}))
    repo = module("gi.repository", Gtk=gtk, GLib=glib, Gdk=module("Gdk"), Gio=module("Gio", ApplicationFlags=Enum()), Graphene=module("Graphene"),
                  Pango=module("Pango", EllipsizeMode=Enum(), WrapMode=Enum()), Gtk4LayerShell=module("Gtk4LayerShell", Edge=Enum(), Layer=Enum(), KeyboardMode=Enum()))
    sys.modules.update({"gi": module("gi", require_version=lambda *a: None, repository=repo), "gi.repository": repo})
