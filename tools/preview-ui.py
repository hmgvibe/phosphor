#!/usr/bin/env python3
"""把主畫面的每一頁畫成網頁，不必有 Linux 就能看版面。執行的是真正的頁面程式和 style.css，資料是範例（tests/fakeapp.py）。
GTK 的版面規則換成對應的網頁寫法，和實際差在字型和零星幾個像素。

  preview-ui.py 輸出.html              全部頁面，每頁都有橫放和直放
  preview-ui.py 輸出.html 菜單 檔案     只畫這幾頁"""
import base64
import html
import json
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tests"))
import fakeapp   # noqa: E402

ALIGN = {"START": "flex-start", "END": "flex-end", "CENTER": "center", "FILL": "stretch"}
TAGS = {"Button": "button", "ToggleButton": "button", "Entry": "entry", "ProgressBar": "progressbar"}


def expands(w, axis):
    """和 GTK 一樣：自己沒有指定時，看裡面有沒有要撐開的。"""
    return w.k[axis] if axis in w.k else any(expands(c, axis) for c in w.kids if shown(c))


def shown(w):
    return w.k.get("visible", True)


def bendable(w):
    """裡面有能縮短或換行的文字，才能比原本的大小窄。"""
    return any("ellipsize" in c.k or c.k.get("wrap") for c in w.walk())


def css(**k):
    return "".join(f"{n.replace('_', '-')}:{v};" for n, v in k.items() if v is not None)


def picture(path):
    path = ROOT / "overlay" / str(path).lstrip("/")
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def inner(w, kind):
    """元件裡面的內容和自己的排列方式：(html, css)。"""
    k = w.k
    kids = [c for c in w.kids if shown(c)]
    if kind == "Box":
        flat = k.get("orientation") == "HORIZONTAL"
        return "".join(draw(c, "row" if flat else "column", k.get("homogeneous")) for c in kids), css(
            display="flex", flex_direction="row" if flat else "column", gap=f"{k.get('spacing', 0)}px")
    if kind == "Grid":
        columns = max((c.cell[0] + c.cell[2] for c in kids), default=1)
        size = "1fr" if k.get("column_homogeneous") else "auto"
        return "".join(draw(c, "grid") for c in kids), css(
            display="grid", grid_template_columns=f"repeat({columns},minmax(0,{size}))", grid_auto_rows="1fr" if k.get("row_homogeneous") else "auto",
            gap=f"{k.get('row_spacing', 0)}px {k.get('column_spacing', 0)}px")
    if kind == "Label":
        x = k.get("xalign", .5)
        text = html.escape(k.get("label", ""))
        cut = "ellipsize" in k
        line = css(white_space="pre-wrap" if k.get("wrap") else "pre", overflow="hidden" if cut else None, text_overflow="ellipsis" if cut else None,
                   min_width=0 if cut else None, text_align="center" if k.get("justify") == "CENTER" else None,
                   font_size=f"{k['px']}px" if "px" in k else None, line_height=k["line"] * 1.448 if "px" in k else None)
        chars = k.get("width_chars")
        return f'<span style="{line}"{" data-cut" if cut else ""}>{text}</span>', css(
            display="flex", align_items="center", justify_content="flex-start" if x == 0 else "flex-end" if x == 1 else "center",
            min_width=f"{chars * .57}em" if chars else None)
    if kind in ("Button", "ToggleButton"):
        if not kids:
            return f"<span>{html.escape(k.get('label', ''))}</span>", css(display="flex", align_items="center", justify_content="center", white_space="pre")
        return "".join(draw(c, "row", True) for c in kids), css(display="flex", align_items="stretch")
    if kind == "Overlay":
        return "".join(draw(c, "stack") for c in kids), css(display="grid", position="relative")
    if kind == "Stack":
        return draw(kids[0], "stack"), css(display="grid")
    if kind == "ScrolledWindow":
        return "".join(draw(c, "scroll") for c in kids), css(display="flex", flex_direction="column", overflow_y="auto", overflow_x="hidden", min_height=0)
    if kind == "Entry":
        return f"<span>{html.escape(k.get('text', ''))}</span><i></i>", css(display="flex", align_items="center")
    if kind == "ProgressBar":
        return f'<trough><prog style="width:{100 * k.get("fraction", 0):.1f}%"></prog></trough>', css(display="flex", flex_direction="column", justify_content="center")
    if kind == "CameraView":
        size = getattr(w, "sample", None)
        return f'<cam style="aspect-ratio:{size[0]}/{size[1]}"></cam>' if size else "", css(display="grid", place_items="center", overflow="hidden")
    return "".join(draw(c, "stack") for c in kids), css(display="grid")


def draw(w, where="stack", even=False):
    """where：放在哪種容器裡（row、column、grid、stack、scroll）。even：容器把空間平均分。"""
    if not shown(w):
        return ""
    kind, k = type(w).__name__, w.k
    if kind in ("Picture", "Image"):
        body, style = "", css(display="block", width="auto")
    else:
        body, style = inner(w, kind)
    for side, name in (("top", "margin_top"), ("bottom", "margin_bottom"), ("left", "margin_start"), ("right", "margin_end")):
        if k.get(name):
            style += f"margin-{side}:{k[name]}px;"
    if "size_request" in k:
        a, b = k["size_request"]
        style += "box-sizing:border-box;" + (f"min-width:{a}px;" if a > 0 else "") + (f"min-height:{b}px;" if b > 0 else "")
        if a > 0 and where == "row":
            style += f"width:{a}px;"
    across, down = ALIGN[k.get("halign", "FILL")], ALIGN[k.get("valign", "FILL")]
    wrap, loose = None, "" if w.css & {"key", "thumb"} or "size_request" in k else "min-width:0;"
    if where in ("row", "column"):
        main, other, axis = (across, down, "hexpand") if where == "row" else (down, across, "vexpand")
        grow = even or expands(w, axis)
        cut = "ellipsize" in k or k.get("wrap") or kind not in ("Label", "Picture", "Image") and bendable(w)
        flex = ("1 1 0" if even else "1 1 auto" if grow else f"0 {1 if cut and where == 'row' else 0} auto") + ";" + (
            "min-width:0;" if cut and where == "row" else "") + ("min-height:0;" if kind == "ScrolledWindow" else "")
        if grow and main != "stretch":      # 多出來的空間留在外面
            wrap = f"display:flex;flex-direction:{where};justify-content:{main};flex:{flex}"
        else:
            style += f"flex:{flex}"
        if other != "stretch":
            (style := style + f"align-self:{other};")
    elif where == "grid":
        x, y, a, b = w.cell
        style += f"grid-column:{x + 1}/span {a};grid-row:{y + 1}/span {b};{loose}justify-self:{across};align-self:{down};"
    elif where == "scroll":
        style += "flex:1 0 auto;"
    else:
        style += f"grid-area:1/1;{loose}justify-self:{across};align-self:{down};"
    names = sorted(w.css - {"enter-next", "enter-back", "enter-wake"})
    names += ["checked"] * bool(k.get("active")) + ["disabled"] * (k.get("sensitive", True) is False)
    tag = TAGS.get(kind, "lab" if kind == "Label" else "div")
    attrs = f' class="{" ".join(names)}" style="{style}"'
    out = f'<img src="{picture(k["file"])}"{attrs}>' if kind in ("Picture", "Image") else f"<{tag}{attrs}>{body}</{tag}>"
    return f'<div style="{wrap}">{out}</div>' if wrap else out


def style():
    text = (fakeapp.SHARE / "phosphor/style.css").read_text(encoding="utf-8")
    colors = dict(re.findall(r"@define-color (\w+) ([^;]+);", text))
    text = re.sub(r"@define-color [^\n]*\n", "", text)
    text = re.sub(r"@(?!keyframes)(\w+)", lambda m: colors[m[1]], text)
    text = text.replace(":checked", ".checked").replace(":disabled", ".disabled").replace("progressbar progress", "progressbar prog")
    return re.sub(r"(^|[,\s])window\b", r"\1.window", text)


FRAME = """*{box-sizing:content-box;margin:0}
.screen{width:2736px;height:1824px;position:relative;overflow:hidden;display:grid;line-height:1.448;font-family:"Noto Sans TC","Noto Sans CJK TC","Noto Sans SC","Microsoft JhengHei",sans-serif}
.screen.tall{width:1824px;height:2736px}.screen *{scrollbar-width:none}.seg>*{z-index:1}.seg>.thumb{z-index:0}.screen>*{min-height:0;min-width:0}.screen button{font-family:inherit;line-height:inherit;cursor:pointer;text-align:left}.screen button>span{overflow:hidden;text-overflow:ellipsis}
.screen button.disabled{pointer-events:none}entry{box-sizing:content-box}entry i{width:3px;height:1.2em;background:currentColor;margin-left:4px}prog{display:block}
.tall cam{transform:rotate(-90deg);height:auto;width:1400px}cam{display:block;height:100%;background:radial-gradient(circle at 50% 38%,#e9c7a6 0 13%,transparent 13.3%),radial-gradient(ellipse at 50% 104%,#4a6a8c 0 42%,transparent 42.3%),linear-gradient(#8fa3ad,#c6b79d)}"""


def render(names, tmp):
    """{頁名: [橫放的 html, 直放的 html]}。"""
    return {name: [f'<div class="screen window{" tall" * tall}">{draw(fakeapp.Fake(tempfile.mkdtemp(dir=tmp), tall).open(name))}</div>'
                   for tall in (False, True)] for name in names}


PAGE = """<!DOCTYPE html><html lang="zh-Hant"><meta charset="utf-8"><title>Phosphor 介面預覽</title>
<style>{frame}
{css}
html{{background:#07090b}}body{{font:15px/1.5 "Noto Sans TC","Microsoft JhengHei UI",sans-serif;color:#9aa7b4}}
#stage{{position:fixed;inset:0 0 0 210px;overflow:hidden}}#stage .screen{{position:absolute;transform-origin:0 0;border-radius:36px}}
nav{{position:fixed;inset:0 auto 0 0;width:210px;overflow-y:auto;padding:14px 10px;box-sizing:border-box}}nav a{{display:block;padding:6px 12px;border-radius:8px;cursor:pointer}}nav a.on{{background:#1c2c47;color:#fff}}nav button{{all:unset;cursor:pointer;display:block;padding:8px 12px;margin-bottom:10px;border-radius:8px;background:#262e37;color:#fff}}
body.bare nav{{display:none}}body.bare #stage{{left:0}}</style>
<nav><button onclick="flip()">轉成直放</button></nav><div id="stage"></div>
<script>
let tall=location.search.includes('tall');const S={data},names=Object.keys(S),nav=document.querySelector('nav'),stage=document.getElementById('stage');
const GO={{'Wi-Fi':'Wi-Fi','主電腦':'主電腦','瀏覽器':'瀏覽器','檔案':'檔案','鏡頭':'鏡頭','系統檢查與更新':'系統檢查','資料碟':'資料夾','硬碟空間與資料碟':'硬碟','手動輸入':'主電腦：手動輸入','新資料夾':'新資料夾','設定 PIN 與加密':'加密','變更 PIN':'輸入新的 PIN','取消':'主畫面','忘記 PIN':'輸入復原金鑰'}};
if(new URLSearchParams(location.search).has('bare'))document.body.classList.add('bare');
names.forEach(n=>{{const a=document.createElement('a');a.textContent=n;a.onclick=()=>show(n);nav.append(a)}});
function fit(){{const s=stage.firstElementChild;if(!s)return;const w=tall?1824:2736,h=tall?2736:1824,k=Math.min(stage.clientWidth/w,stage.clientHeight/h);s.style.transform=`scale(${{k}})`;s.style.left=(stage.clientWidth-w*k)/2+'px';s.style.top=(stage.clientHeight-h*k)/2+'px'}}
function flip(){{tall=!tall;nav.firstChild.textContent=tall?'轉成橫放':'轉成直放';show(decodeURIComponent(location.hash.slice(1)))}}
function show(n){{stage.innerHTML=S[n][+tall];[...nav.querySelectorAll('a')].forEach(a=>a.classList.toggle('on',a.textContent==n));fit();history.replaceState(0,'','#'+encodeURIComponent(n));window.faults=check()}}
/* 找出被切掉或超出範圍的內容 */
function check(){{const bad=[];stage.querySelectorAll('.screen *').forEach(e=>{{if(e.closest('[data-cut]')||e.tagName=='CAM')return;const s=getComputedStyle(e);
 if(e.scrollWidth>e.clientWidth+2&&s.display!='inline'&&!/auto/.test(s.overflowX))bad.push('寬 '+(e.className||e.tagName)+' '+e.textContent.slice(0,24)+' '+e.scrollWidth+'>'+e.clientWidth);
 if(e.scrollHeight>e.clientHeight+6&&s.display!='inline'&&s.overflowY!='visible')bad.push('高 '+(e.className||e.tagName)+' '+e.textContent.slice(0,24)+' '+e.scrollHeight+'>'+e.clientHeight)}});return bad}}
stage.onclick=e=>{{const b=e.target.closest('button');if(!b)return;const seg=b.closest('.seg');
 if(seg){{const all=[...seg.querySelectorAll('button')],t=seg.querySelector('.thumb');all.forEach((x,i)=>{{x.classList.toggle('checked',x==b);t.classList.toggle('at'+i,x==b)}});return}}
 if(b.querySelector('.track')||b.classList.contains('confirm')||b.classList.contains('pick')){{b.classList.toggle('checked');return}}
 if(b.classList.contains('icon')&&b.querySelector('img')&&b.parentNode.querySelector('.title')){{const now=decodeURIComponent(location.hash.slice(1));show(now=='菜單'||!S['菜單']?'主畫面':'菜單');return}}
 if(b.classList.contains('icon')){{show([...b.parentNode.children].indexOf(b)==0&&S['菜單']?'菜單':'電源');return}}
 const t=(b.querySelector('.name')||b).textContent.trim();if(S[GO[t]])show(GO[t])}};
onresize=fit;show(decodeURIComponent(location.hash.slice(1)) in S?decodeURIComponent(location.hash.slice(1)):names[0]);
</script></html>"""


def main(out, *names):
    with tempfile.TemporaryDirectory() as tmp:
        scenes = render(names or fakeapp.SCENES, tmp)
    data = json.dumps(scenes, ensure_ascii=False).replace("</", "<\\/")
    pathlib.Path(out).write_text(PAGE.format(frame=FRAME, css=style(), data=data), encoding="utf-8", newline="\n")
    print(f"{len(scenes)} 頁 → {out}")


if __name__ == "__main__":
    main(*sys.argv[1:])
