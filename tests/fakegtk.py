"""測試用的假 GTK：不需要畫面就能走過主畫面的頁面，抓名稱錯誤和流程錯誤。只驗證邏輯，不驗證外觀。"""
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

    def connect(self, name, f, *a):
        self.handlers.setdefault(name, []).append((f, a))

    def emit(self, name, *x):
        for f, a in self.handlers.get(name, []):
            f(self, *x, *a)

    def append(self, child):
        self.kids.append(child)
        child.parent = self

    def set_child(self, child):
        self.kids = []
        self.append(child)

    def remove(self, child):
        self.kids.remove(child)
        child.parent = None

    def get_first_child(self):
        return self.kids[0] if self.kids else None

    def get_root(self):
        w = self
        while w.parent:
            w = w.parent
        return w if w.top else None

    def add_css_class(self, name):
        self.css.add(name)

    def set_label(self, text):
        assert isinstance(text, str), text
        self.k["label"] = text

    def get_label(self):
        return self.k.get("label", "")

    def get_active(self):
        return self.k.get("active", False)

    def set_active(self, on):
        self.k["active"] = on
        self.emit("toggled")

    def set_fraction(self, part):
        self.k["fraction"] = part

    def grab_focus(self):
        assert self.get_root(), "不在視窗裡就搶焦點"

    def walk(self):
        yield self
        for kid in self.kids:
            yield from kid.walk()

    def texts(self):
        return [w.get_label() for w in self.walk() if w.get_label()]

    def click(self, text):
        found = [w for w in self.walk() if w.get_label() == text]
        assert found, (text, self.texts())
        w = found[0]
        while "clicked" not in w.handlers:
            w = w.parent
        w.emit("clicked")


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
    gtk = module("Gtk", Orientation=Enum(), Align=Enum())
    gtk.__getattr__ = lambda name: Widget      # 其他元件都用同一種
    glib = module("GLib", timeout_add=add)
    repo = module("gi.repository", Gtk=gtk, GLib=glib, Gdk=module("Gdk"), Graphene=module("Graphene"),
                  Pango=module("Pango", EllipsizeMode=Enum()), Gtk4LayerShell=module("Gtk4LayerShell", Edge=Enum(), Layer=Enum(), KeyboardMode=Enum()))
    sys.modules.update({"gi": module("gi", require_version=lambda *a: None, repository=repo), "gi.repository": repo})
