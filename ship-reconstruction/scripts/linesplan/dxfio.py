"""只读读取 DXF 模型空间：把图元整理成几类带句柄的几何对象。不认船名、不认句柄、不带任何坐标常数。"""
import re

import numpy as np
import ezdxf
from ezdxf import path as ezpath

CURVE_TYPES = ("SPLINE", "LWPOLYLINE", "POLYLINE", "ARC", "ELLIPSE", "CIRCLE")
FIX = [("%%u", ""), ("%%U", ""), ("%%c", "φ"), ("%%C", "φ"), ("%%d", "°"), ("%%D", "°"), ("%%p", "±"), ("%%P", "±")]


P_BIGFONT = re.compile(r"\\M\+(.)([0-9A-Fa-f]{4})")
POLY_SEG = "{h}#{k}"                               # 多段线里横平竖直的那一段的记号：句柄 # 第几段
BIGFONTS = ("gb18030", "big5", "cp932", "cp949")      # 简体、繁体、日文、韩文的大字体各用一种编码；国内的船图几乎都是第一种


def unescape_bigfont(s, enc):
    """大字体（SHX 中文大字体）的字，有的转换器写成转义 \\M+nXXXX：n 是一个字符，XXXX 是这个字在大字体里的编码（十六进制）。
    按 enc 解开；有一个解不开就返回 None（宁可留着原样，也不留一半解开的）。"""
    try:
        return P_BIGFONT.sub(lambda m: bytes.fromhex(m.group(2)).decode(enc), s)
    except UnicodeDecodeError:
        return None


def pick_bigfont(texts):
    """图上带大字体转义的文字，按候选编码依次试，取第一个能全部解开的；都解不开返回 None。texts 是还没整理的原始文字。"""
    esc = [t for t in texts if "\\M+" in t]
    if not esc:
        return None
    for enc in BIGFONTS:
        if all(unescape_bigfont(t, enc) is not None for t in esc):
            return enc
    return None


def clean_text(s, bigfont=None):
    """文字整理：去掉排版控制码，压缩空白。bigfont 给了（gb18030 一类的编码名），就把大字体转义按它解开；解不开的留着原样。"""
    s = str(s)
    if bigfont and "\\M+" in s:
        s = unescape_bigfont(s, bigfont) or s
    for a, b in FIX:
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def scale_unit(doc):
    """图纸的尺度单位：模型空间里数字文字字高的中位数；没有数字的单行文字时，用数字的多行文字（MTEXT）的字高；
    再没有退回全部单行文字，再没有就取 1。后面所有的容差都按它取相对值，图纸单位是毫米还是米都一样适用。
    只在图上没有数字的单行文字时才看多行文字：有单行文字的图，尺度单位和以前一样。"""
    hs = []
    others = []
    multi = []
    for e in doc.modelspace():
        if e.dxftype() == "TEXT" and e.dxf.text.strip():
            (hs if any(ch.isdigit() for ch in e.dxf.text) else others).append(abs(e.dxf.height))
        elif e.dxftype() == "MTEXT" and e.text.strip() and any(ch.isdigit() for ch in e.text):
            multi.append(abs(e.dxf.char_height))
    return float(np.median(hs or multi or others or [1.0]))


def cluster(vals, tol):
    """把相近的数并成组：和这一组的第一个数相差不超过 tol 的算同组（用第一个数当基准，免得密密麻麻的数一路串成一大组）。
    返回按大小排的组，每组 {"vals": 成员, "v": 代表值（成员平均）}。"""
    out = []
    for v in sorted(vals):
        if out and abs(v - out[-1]["vals"][0]) <= tol:
            out[-1]["vals"].append(v)
        else:
            out.append({"vals": [v]})
    for g in out:
        g["v"] = sum(g["vals"]) / len(g["vals"])
    return out


class Text:
    __slots__ = ("text", "x", "y", "h", "rot", "handle", "align")

    def __init__(self, text, x, y, h, rot, handle, align):
        self.text, self.x, self.y, self.h, self.rot, self.handle, self.align = text, x, y, h, rot, handle, align

    def __repr__(self):
        return f"TEXT {self.handle} ({self.x:.0f},{self.y:.0f}) {self.text!r}"


def _axis_segments(a, b):
    """一条线段是不是横平竖直的。按“倾角不到 0.1 度”认，不用绝对的毫米数，图纸单位变了也适用。"""
    if a[0] != b[0] and abs(a[1] - b[1]) <= 1e-3 * abs(a[0] - b[0]):
        return "H"
    if a[1] != b[1] and abs(a[0] - b[0]) <= 1e-3 * abs(a[1] - b[1]):
        return "V"
    return None


class Drawing:
    """一张 DXF 的模型空间内容。坐标一律是图纸坐标，原样不动。"""

    def __init__(self, path, flatten=None, bigfont=None):
        self.doc = ezdxf.readfile(str(path))
        self.msp = self.doc.modelspace()
        self.scale = scale_unit(self.doc)
        self.hlines, self.vlines, self.dlines, self.curves, self.texts, self.dims, self.other = [], [], [], [], [], [], []
        # 大字体转义：ODA 一类转换器原样留着（“主甲板边线”写成 \\M+5D6F7\\M+5BCD7…），LibreDWG 一类已经解成汉字。
        # 不解开的话行表头、组表头全认不出来。不给 bigfont 就自己按候选编码挑一个，挑的结果记在 bigfont 里。
        raw = [e.dxf.text for e in self.msp if e.dxftype() == "TEXT"]
        raw += [e.dxf.text for b in self.doc.blocks if not b.name.lower().startswith(("*model_space", "*paper_space"))
                for e in b if e.dxftype() == "TEXT"]                                              # 块里的文字也要用同一个编码（模型空间本身也是一个块，不重复数）
        self.bigfont = bigfont or pick_bigfont(raw)
        self.text_encoding = dict(大字体转义的文字数=sum(1 for t in raw if "\\M+" in t), 解码用的编码=self.bigfont)
        self._walk(self.msp, flatten or 0.004 * self.scale)
        self.text_encoding["没解开的文字数"] = sum(1 for t in self.texts if "\\M+" in t.text)

    def _walk(self, layout, flatten):
        for e in layout:
            t = e.dxftype()
            h = e.dxf.handle
            if t == "LINE":
                a, b = (e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)
                kind = _axis_segments(a, b)
                if kind == "H":
                    self.hlines.append((a[1], min(a[0], b[0]), max(a[0], b[0]), h))
                elif kind == "V":
                    self.vlines.append((a[0], min(a[1], b[1]), max(a[1], b[1]), h))
                else:
                    self.dlines.append((a, b, h))
            elif t in CURVE_TYPES:
                pts = np.array([(p[0], p[1]) for p in ezpath.make_path(e).flattening(flatten)])
                if len(pts) >= 2:
                    if t in ("LWPOLYLINE", "POLYLINE"):       # 多段线里横平竖直的段当作表格线
                        for k, (a, b) in enumerate(zip(pts[:-1], pts[1:])):
                            hs = POLY_SEG.format(h=h, k=k)     # 记成“句柄#第几段”，不和多段线本身的句柄混在一起
                            kind = _axis_segments(a, b)
                            if kind == "H":
                                self.hlines.append((float(a[1]), float(min(a[0], b[0])), float(max(a[0], b[0])), hs))
                            elif kind == "V":
                                self.vlines.append((float(a[0]), float(min(a[1], b[1])), float(max(a[1], b[1])), hs))
                    self.curves.append(dict(pts=pts, handle=h, type=t, entity=e))
            elif t == "TEXT":
                align, ap, ins = e.get_placement()
                pt = ins if (ap is None or align == "LEFT") else ap
                self.texts.append(Text(clean_text(e.dxf.text, self.bigfont), pt.x, pt.y, e.dxf.height, e.dxf.rotation, h, str(align)))
            elif t == "MTEXT":
                self.texts.append(Text(clean_text(e.plain_text(), self.bigfont), e.dxf.insert.x, e.dxf.insert.y, e.dxf.char_height, e.dxf.rotation, h, "MTEXT"))
            elif t == "DIMENSION":
                shown = []
                try:
                    blk = self.doc.blocks.get(e.dxf.geometry)
                    for ve in blk if blk is not None else []:
                        if ve.dxftype() == "MTEXT":
                            shown.append(clean_text(ve.text, self.bigfont))
                        elif ve.dxftype() == "TEXT":
                            shown.append(clean_text(ve.dxf.text, self.bigfont))
                except Exception:
                    pass
                p = lambda k: (e.dxf.get(k).x, e.dxf.get(k).y) if e.dxf.get(k) else None
                try:
                    meas = e.get_measurement()
                except Exception:
                    meas = None
                self.dims.append(dict(handle=h, dimtype=int(e.dxf.dimtype) & 7, text=" ".join(shown), measurement=meas, p1=p("defpoint"), p2=p("defpoint2"), p3=p("defpoint3")))
            elif t == "INSERT":
                self._walk(e.virtual_entities(), flatten)
            else:
                self.other.append((t, h))

    def texts_in(self, x0, x1, y0, y1):
        return [t for t in self.texts if x0 <= t.x <= x1 and y0 <= t.y <= y1]

    def curves_in(self, x0, x1, y0, y1, frac=0.9):
        """大部分点落在窗口里的曲线。"""
        out = []
        for c in self.curves:
            p = c["pts"]; m = (p[:, 0] >= x0) & (p[:, 0] <= x1) & (p[:, 1] >= y0) & (p[:, 1] <= y1)
            if m.mean() >= frac:
                out.append(c)
        return out
