#!/usr/bin/env python3
"""產生 Phosphor 開機動畫（Plymouth 主題）和預覽頁。只有改設計時才需要執行，產生的檔案會放進 git。
用法：make-splash.py [預覽.html]    需要 Pillow"""
import base64, io, json, math, os, re, sys
from PIL import Image, ImageDraw, ImageFilter

ART = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../overlay/usr/local/share/surface/")
THEME = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../overlay/usr/share/plymouth/themes/phosphor")
INK, SUN, BG = (0xE8, 0xEC, 0xF0), (0xFF, 0xC4, 0x66), (0x10, 0x14, 0x18)
SCALE, SS = 3, 4          # 每單位 3 像素（2736x1824 上名字寬約 1040），4 倍取樣再縮小
MARK = 5 / 6              # 標誌縮成字母大小的比例，和品牌資料夾的橫式一致
DRAW, RISE = 40, 20       # 畫輪廓、日出的張數，每秒 50 張
FOOT = "M21 80V31a11 11 0 0 1 11 -11H64a11 11 0 0 1 11 11V45a11 11 0 0 1 -11 11H32a11 11 0 0 1 -11 -11"
BOWL = "M11 4H17a11 11 0 0 1 11 11V25a11 11 0 0 1 -11 11H11a11 11 0 0 1 -11 -11V15a11 11 0 0 1 11 -11"
LETTERS = {"h": (28, "M0 -14V36M0 15a11 11 0 0 1 11 -11H17a11 11 0 0 1 11 11V36"), "o": (28, BOWL),
           "s": (24, "M23 4H8.5a8 8 0 0 0 0 16H15.5a8 8 0 0 1 0 16H1"), "p": (28, BOWL + "M0 25V52"),
           "r": (17, "M0 4V36M0 15a11 11 0 0 1 11 -11H16")}


def sample(path, step=.2):
    """把路徑（M、L、H、V、圓弧 a）變成密集的點，每一筆一個清單。"""
    strokes, x, y = [], 0, 0
    for op, args in re.findall(r"([MLHVa])([^MLHVa]*)", path):
        n = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
        if op == "M":
            x, y = n
            strokes.append([(x, y)])
            continue
        if op == "a":
            r, sweep, dx, dy = n[0], n[4], n[5], n[6]
            half = math.hypot(dx, dy) / 2
            h = math.sqrt(max(0, r * r - half * half)) * (1 if sweep else -1)
            cx, cy = x + dx / 2 - dy / (2 * half) * h, y + dy / 2 + dx / (2 * half) * h
            a = math.atan2(y - cy, x - cx)
            turn = (math.atan2(y + dy - cy, x + dx - cx) - a) % (2 * math.pi) - (0 if sweep else 2 * math.pi)
            k = math.ceil(abs(turn) * r / step)
            strokes[-1] += [(cx + r * math.cos(a + turn * i / k), cy + r * math.sin(a + turn * i / k)) for i in range(1, k + 1)]
            x, y = x + dx, y + dy
            continue
        tx, ty = n if op == "L" else (n[0], y) if op == "H" else (x, n[0])
        k = max(1, math.ceil(math.hypot(tx - x, ty - y) / step))
        strokes[-1] += [(x + (tx - x) * i / k, y + (ty - y) * i / k) for i in range(1, k + 1)]
        x, y = tx, ty
    return strokes


class Canvas:
    """box 是以單位表示的 (左, 上, 右, 下)。顏色和透明度分開畫，縮小時邊緣才不會變黑。"""
    def __init__(self, box, unit, color):
        self.box, self.k = box, unit * SS
        self.size = [round((box[i + 2] - box[i]) * unit) for i in (0, 1)]
        big = tuple(v * SS for v in self.size)
        self.rgb, self.a = Image.new("RGB", big, color), Image.new("L", big, 0)
        self.drgb, self.da = ImageDraw.Draw(self.rgb), ImageDraw.Draw(self.a)

    def dot(self, x, y, r, color=None):
        x, y, r = (x - self.box[0]) * self.k, (y - self.box[1]) * self.k, r * self.k
        self.da.ellipse((x - r, y - r, x + r, y + r), fill=255)
        if color:
            self.drgb.ellipse((x - r, y - r, x + r, y + r), fill=color)

    def image(self):
        out = self.rgb.resize(self.size, Image.LANCZOS)
        out.putalpha(self.a.resize(self.size, Image.LANCZOS))
        return out


def ease(x):
    x = min(1, max(0, x))
    return x * x * (3 - 2 * x)


def mix(a, b, k):
    return tuple(round(p + (q - p) * k) for p, q in zip(a, b))


UNIT = SCALE * MARK       # 標誌的 1 單位是幾個像素
BOX = (14, 13, 82, 87)    # 標誌的畫布


def outline(progress):
    pts = sample(FOOT)[0]
    n = max(1, round(len(pts) * progress))
    c, tip = Canvas(BOX, UNIT, INK), 26 / .2
    fade = 1 - ease((progress - .8) / .2)   # 快畫完時，光點變回線條的顏色
    for i in range(n):
        c.dot(*pts[i], 4.5, mix(INK, SUN, max(0, 1 - (n - 1 - i) / tip) * fade))
    return c.image()


def sun(progress):
    c = Canvas(BOX, UNIT, SUN)
    c.dot(48, 51.5 + 13 * (1 - progress), 12)
    top = round((52.5 - BOX[1]) * c.k)      # 螢幕下緣以下看不到；多留一點，藏在線條後面
    c.da.rectangle((0, top, *c.a.size), fill=0)
    return c.image()


def glow(size=460):
    a = Image.new("L", (size, size), 0)
    px = a.load()
    for y in range(size):
        for x in range(size):
            d = math.hypot(x + .5 - size / 2, y + .5 - size / 2) / (size / 2)
            px[x, y] = round(120 * max(0, 1 - d) ** 2.2)
    out = Image.new("RGB", (size, size), SUN)
    out.putalpha(a)
    return out


def build():
    """回傳 ({檔名: 影像}, 版面數字)。所有位置都是相對於螢幕中央的像素。"""
    files = {f"p{i}.png": outline(ease((i + 1) / DRAW) if i < DRAW - 1 else 1) for i in range(DRAW)}
    files.update({f"s{i}.png": sun(1 - (1 - (i + 1) / RISE) ** 3) for i in range(RISE)})
    files["glow.png"] = glow()
    at, letters = 45 + 19, []
    for c in "hosphor":
        letters.append((c, at))
        at += LETTERS[c][0] + 17
    width = at - 17
    pad, top, bottom = 6, -20, 58
    for c in LETTERS:
        cv = Canvas((-pad, top, LETTERS[c][0] + pad, bottom), SCALE, INK)
        for stroke in sample(LETTERS[c][1]):
            for x, y in stroke:
                cv.dot(x, y, 3.75)
        files[f"{c}.png"] = cv.image()
    left, base = -width * SCALE / 2, 16 * SCALE           # 名字左緣、基線（字母 y=36 的位置）
    where = {
        "alone": round(-(48 - BOX[0]) * UNIT), "px": round(left + (BOX[0] - 21) * UNIT),
        "py": round(base - (80 - BOX[1]) * UNIT), "ly": round(base + (top - 36) * SCALE),
        "gx": round((48 - BOX[0]) * UNIT - 230), "gy": round((49 - BOX[1]) * UNIT - 230),
        "letters": [(c, round(left + (x - pad) * SCALE)) for c, x in letters]}
    # 停在最後的靜態圖，桌面準備好之前接著顯示，畫面才不會中斷
    final = Image.new("RGB", (1240, 520), BG)
    def put(name, x, y, k=1.0):
        im = files[name]
        final.paste(im, (620 + x, 260 + y), im.getchannel("A").point(lambda v: round(v * k)))
    put("glow.png", where["px"] + where["gx"], where["py"] + where["gy"], .55)
    put(f"s{RISE - 1}.png", where["px"], where["py"])
    put(f"p{DRAW - 1}.png", where["px"], where["py"])
    for c, x in where["letters"]:
        put(f"{c}.png", x, where["ly"])
    files["final.png"] = final
    return files, where


def logo(unit=1.25):
    """主畫面左上角的橫式 logo。裁到筆畫邊緣，左緣才能和時鐘、按鈕對齊。"""
    place = lambda x, y: ((x - 21) * MARK, (y - 80) * MARK + 36)
    c = Canvas((-3.75, -17.75, 353.75, 55.75), unit, INK)
    c.dot(*place(48, 51.5), 12 * MARK, SUN)
    c.da.rectangle((0, round((place(0, 54)[1] - c.box[1]) * c.k), *c.a.size), fill=0)
    for x, y in sample(FOOT)[0]:
        c.dot(*place(x, y), 3.75, INK)
    at = 64
    for name in "hosphor":
        for stroke in sample(LETTERS[name][1]):
            for x, y in stroke:
                c.dot(at + x, y, 3.75, INK)
        at += LETTERS[name][0] + 17
    return c.image()


# 按鈕和菜單的圖示，畫在 24x24 的格子裡
ICONS = {"settings": "M4 6.5H20M4 12H20M4 17.5H20",
         "power": "M12 3.5V11.5M7 6.6a7.6 7.6 0 0 0 5 13.32a7.6 7.6 0 0 0 5 -13.32",
         "back": "M14 5.5L7.5 12L14 18.5",
         "wifi": "M3.5 9.6a12 12 0 0 1 17 0M6.6 13a7.7 7.7 0 0 1 10.8 0M9.7 16.3a3.4 3.4 0 0 1 4.6 0M12 19.3V19.4",
         "host": "M5.5 4.5H18.5a2 2 0 0 1 2 2V14a2 2 0 0 1 -2 2H5.5a2 2 0 0 1 -2 -2V6.5a2 2 0 0 1 2 -2M12 16V20M8.5 20H15.5",
         "browser": "M3.5 12a8.5 8.5 0 0 1 17 0a8.5 8.5 0 0 1 -17 0M3.5 12H20.5M12 3.5a13 13 0 0 1 0 17M12 3.5a13 13 0 0 0 0 17",
         "folder": "M3.5 18V6.5a1.5 1.5 0 0 1 1.5 -1.5H9L11.5 7.5H19a1.5 1.5 0 0 1 1.5 1.5V18a1.5 1.5 0 0 1 -1.5 1.5H5a1.5 1.5 0 0 1 -1.5 -1.5",
         "file": "M7 3.5H13.5L18.5 8.5V19a1.5 1.5 0 0 1 -1.5 1.5H7a1.5 1.5 0 0 1 -1.5 -1.5V5a1.5 1.5 0 0 1 1.5 -1.5M13.5 3.5V8.5H18.5",
         "camera": "M5 7.5H7.5L9 5H15L16.5 7.5H19a1.5 1.5 0 0 1 1.5 1.5V17.5a1.5 1.5 0 0 1 -1.5 1.5H5a1.5 1.5 0 0 1 -1.5 -1.5V9a1.5 1.5 0 0 1 1.5 -1.5"
                   "M8.6 13a3.4 3.4 0 0 1 6.8 0a3.4 3.4 0 0 1 -6.8 0",
         "check": "M12 3.5L19 6V12a9.5 9.5 0 0 1 -7 8.5a9.5 9.5 0 0 1 -7 -8.5V6L12 3.5M9 12L11.2 14.2L15.2 9.8",
         "download": "M12 4V14.5M7.5 10.5L12 15L16.5 10.5M4.5 19.5H19.5",
         "disk": "M5.5 13.5H18.5a2 2 0 0 1 2 2V17.5a2 2 0 0 1 -2 2H5.5a2 2 0 0 1 -2 -2V15.5a2 2 0 0 1 2 -2M4 14.2L6.3 6a1.5 1.5 0 0 1 1.4 -1"
                 "H16.3a1.5 1.5 0 0 1 1.4 1L20 14.2M17 16.5V16.6",
         "usb": "M8 10.5H16a1.5 1.5 0 0 1 1.5 1.5V19a1.5 1.5 0 0 1 -1.5 1.5H8a1.5 1.5 0 0 1 -1.5 -1.5V12a1.5 1.5 0 0 1 1.5 -1.5M8.5 10.5V3.5H15.5V10.5"}


def icon(name, unit=2.25):
    c = Canvas((0, 0, 24, 24), unit, INK)
    for stroke in sample(ICONS[name], .05):
        for x, y in stroke:
            c.dot(x, y, .9)
    return c.image()


SCRIPT = '''# Phosphor 開機動畫。由 tools/make-splash.py 產生，要改請改那裡。每秒 50 張。
Window.SetBackgroundTopColor(%(bg)s);
Window.SetBackgroundBottomColor(%(bg)s);
DRAW = %(draw)d;
RISE = %(rise)d;
for (i = 0; i < DRAW; i++) P[i] = Image("p" + i + ".png");
for (i = 0; i < RISE; i++) S[i] = Image("s" + i + ".png");
%(letters)s
COUNT = %(count)d;
glow = Sprite(Image("glow.png"));
sun = Sprite();
mark = Sprite();
glow.SetOpacity(0);
for (i = 0; i < COUNT; i++) {
  L[i].sprite = Sprite(L[i].image);
  L[i].sprite.SetOpacity(0);
}
t = 0;

fun ease(x) {
  if (x < 0) x = 0;
  if (x > 1) x = 1;
  return x * x * (3 - 2 * x);
}

# line：輪廓畫到第幾張；rise：太陽升到第幾張，-1 是還沒出來；slide：0 在中央，1 在名字左邊
fun show(line, rise, slide, light) {
  cx = Window.GetX() + Window.GetWidth() / 2;
  cy = Window.GetY() + Window.GetHeight() / 2;
  x = Math.Int(cx + %(alone)d + (%(px)d - %(alone)d) * slide);
  y = Math.Int(cy + %(py)d);
  if (line >= 0) {
    mark.SetImage(P[line]);
    mark.SetPosition(x, y, 20);
    mark.SetOpacity(1);
  } else mark.SetOpacity(0);
  if (rise >= 0) {
    sun.SetImage(S[rise]);
    sun.SetPosition(x, y, 10);
    sun.SetOpacity(1);
  } else sun.SetOpacity(0);
  glow.SetPosition(x + %(gx)d, y + %(gy)d, 1);
  glow.SetOpacity(light);
}

fun letters(from) {
  for (i = 0; i < COUNT; i++) {
    k = ease((t - from - i * 4) / 20);
    L[i].sprite.SetPosition(Math.Int(Window.GetX() + Window.GetWidth() / 2 + L[i].x - 30 * (1 - k)),
                            Math.Int(Window.GetY() + Window.GetHeight() / 2 + %(ly)d), 20);
    L[i].sprite.SetOpacity(k);
  }
}

fun boot() {
  line = t;
  if (line > DRAW - 1) line = DRAW - 1;
  rise = t - DRAW;
  if (rise < 0) rise = -1;
  if (rise > RISE - 1) rise = RISE - 1;
  light = 0.55 * ease((t - DRAW) / 30);
  if (t > 128) light = 0.55 + 0.3 * Math.Sin((t - 128) / 26);   # 還沒開好就緩緩呼吸，約 3.3 秒一次
  show(line, rise, ease((t - 58) / 26), light);
  letters(80);
}

# 關機：太陽落下，輪廓收回
fun shutdown() {
  rise = RISE - 1 - t;
  if (rise < 0) rise = -1;
  line = DRAW - 1;
  if (t > 16) line = DRAW - 1 - (t - 16) * 2;
  if (line < 0) line = -1;
  show(line, rise, 0, 0.55 * (1 - ease(t / 20)));
}

# 實際經過的秒數。換成真正的顯示驅動時動畫會停一下，落後就一次走兩張，慢慢追回來
now = 0;
begin = -1;
fun clock(seconds, part) {
  global.now = seconds;
}
Plymouth.SetBootProgressFunction(clock);

mode = Plymouth.GetMode();
fun refresh() {
  if (begin < 0 && now > 0) global.begin = now - t / 50;
  if (Window.GetWidth() > 0) {
    if (mode == "shutdown" || mode == "reboot") shutdown();
    else {
      boot();
      if (begin >= 0 && now - begin > t / 50 + 0.1) global.t++;
    }
    global.t++;
  }
}
Plymouth.SetRefreshFunction(refresh);
'''

PREVIEW = '''<!DOCTYPE html><html lang="zh-Hant"><meta charset="utf-8"><title>Phosphor 開機動畫</title>
<style>body{margin:0;background:#0B0E11;color:#9aa7b4;font:15px/1.5 "Noto Sans TC","Microsoft JhengHei UI",sans-serif;display:grid;place-items:center;min-height:100vh;gap:14px;align-content:center}
canvas{width:min(94vw,calc(86vh*1.5));border-radius:14px;background:#101418}button{font:inherit;color:#e8ecf0;background:#1d242c;border:0;border-radius:10px;padding:10px 20px;margin:0 6px;cursor:pointer}</style>
<canvas id="c" width="2736" height="1824"></canvas><div><button onclick="go('boot')">重播開機</button><button onclick="go('shutdown')">播放關機</button></div>
<script>
const W=%(where)s,DRAW=%(draw)d,RISE=%(rise)d,SRC=%(src)s,I={};
const g=c.getContext('2d');let t=0,mode='boot',last=0;
const ease=x=>{x=Math.min(1,Math.max(0,x));return x*x*(3-2*x)};
const put=(n,x,y,o)=>{if(o>0){g.globalAlpha=Math.min(1,o);g.drawImage(I[n],Math.trunc(x),Math.trunc(y))}};
function show(line,rise,slide,light){const x=1368+W.alone+(W.px-W.alone)*slide,y=912+W.py;put('glow.png',x+W.gx,y+W.gy,light);if(rise>=0)put('s'+rise+'.png',x,y,1);if(line>=0)put('p'+line+'.png',x,y,1)}
function frame(){g.globalAlpha=1;g.fillStyle='#101418';g.fillRect(0,0,2736,1824);
 if(mode=='boot'){let r=t-DRAW;r=r<0?-1:Math.min(r,RISE-1);show(Math.min(t,DRAW-1),r,ease((t-58)/26),t>128?.55+.3*Math.sin((t-128)/26):.55*ease((t-DRAW)/30));
  W.letters.forEach(([n,x],i)=>{const k=ease((t-80-i*4)/20);put(n+'.png',1368+x-30*(1-k),912+W.ly,k)})}
 else show(t>16?Math.max(-1,DRAW-1-(t-16)*2):DRAW-1,Math.max(-1,RISE-1-t),0,.55*(1-ease(t/20)));t++}
function go(m){mode=m;t=0}
function loop(n){if(n-last>=19){last=n;frame()}requestAnimationFrame(loop)}
Promise.all(Object.entries(SRC).map(([k,v])=>{I[k]=new Image;I[k].src='data:image/png;base64,'+v;return I[k].decode()})).then(()=>{window.ready=1;requestAnimationFrame(loop)});
</script></html>'''


def app_icon(size=256):
    """連接助手在 Windows 上的圖示：深色圓角底，才能同時用在淺色和深色工作列。"""
    unit = size / 104
    c = Canvas((-4, -2, 100, 102), unit, BG)
    c.da.rounded_rectangle((0, 0, c.a.size[0] - 1, c.a.size[1] - 1), 24 * c.k, fill=255)
    c.drgb.ellipse([(v - o) * c.k for v, o in ((36, -4), (39.5, -2), (60, -4), (63.5, -2))], fill=SUN)
    c.drgb.rectangle((0, round(54.5 * c.k), *c.a.size), fill=BG)
    r = 5.5 * c.k      # 比 logo 粗一點，縮到 16 像素才看得清楚
    for x, y in sample(FOOT)[0]:
        x, y = (x + 4) * c.k, (y + 2) * c.k
        c.drgb.ellipse((x - r, y - r, x + r, y + r), fill=INK)
    return c.image()


def art():
    logo().save(ART + "logo.png", "PNG", optimize=True)
    for name in ICONS:
        icon(name).save(f"{ART}{name}.png", "PNG", optimize=True)
    app_icon().save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../helper/phosphor.ico"),
                    sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])


def main(preview=None):
    files, where = build()
    os.makedirs(THEME, exist_ok=True)
    for old in os.listdir(THEME):
        if old.endswith(".png"):
            os.remove(os.path.join(THEME, old))
    art()
    data = {}
    for name, im in files.items():
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        data[name] = buf.getvalue()
        with open(os.path.join(THEME, name), "wb") as f:
            f.write(data[name])
    letters = "\n".join(f'L[{i}].image = Image("{c}.png");\nL[{i}].x = {x};' for i, (c, x) in enumerate(where["letters"]))
    numbers = {k: v for k, v in where.items() if k != "letters"}
    script = SCRIPT % {"bg": ", ".join(f"{v / 255:.4f}" for v in BG), "draw": DRAW, "rise": RISE,
                       "count": len(where["letters"]), **numbers, "letters": letters}
    write(os.path.join(THEME, "phosphor.script"), script)
    here = "/usr/share/plymouth/themes/phosphor"
    write(os.path.join(THEME, "phosphor.plymouth"), "[Plymouth Theme]\nName=Phosphor\nDescription=Phosphor\nModuleName=script\n\n"
          f"[script]\nImageDir={here}\nScriptFile={here}/phosphor.script\n")
    print(f"{len(data)} 張圖，共 {sum(map(len, data.values())) // 1024} KB")
    if preview:
        src = {k: base64.b64encode(v).decode() for k, v in data.items() if k != "final.png"}
        write(preview, PREVIEW % {"where": json.dumps(where), "draw": DRAW, "rise": RISE, "src": json.dumps(src)})


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


if __name__ == "__main__":
    main(*sys.argv[1:2])
