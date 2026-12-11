#!/usr/bin/env python3
"""图纸预览：把一张 DXF（DWG 经转换器）的模型空间画成 PNG，给智能体和人“看图”用——读表认不出来、要判断哪个视图是哪个、
船首朝哪、表在图的什么位置时，先看这个。只读图、不改图，不认任何船型。

  python scripts/preview.py <图纸.dxf|.dwg> --out <新目录> [--width 2400] [--window x0 y0 x1 y1] [--oda <转换器>] [--bigfont <编码>]

- 线、多段线、样条、圆弧、圆、椭圆都画出来（块引用里的也画）；尺寸标注画它块里的线。
- 文字：内容全是 ASCII（英文、数字）的按点阵字画出来；带中文等非 ASCII 字符的画成一个蓝框，左上角写它的编号，文字内容按编号列在
  preview.json 的 texts 里（这个点阵字库里没有汉字）。字太小（不到 5 个像素高）的不画，只数着。
- --window 给图纸坐标的一个矩形（x0 y0 x1 y1）就只画这一块（放大看表格、表头）；不给就画全图。
- 不依赖任何绘图库：numpy 栅格化，PNG 自己写。同一个窗口、同一个宽度，两次画出来逐字节一样。

输出（--out 目录里）：preview.png、preview.json（画的是哪张图、哪个窗口、每个像素合多少图纸单位；每个文字的编号、内容、位置）。
退出码：0 画出来了；4 图读不了（不是 DXF、截断了、DWG 转不出）；2 命令行参数写错；1 失败（异常）。"""
import argparse
import hashlib
import json
import struct
import sys
import traceback
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cad_input import convert                                   # noqa: E402
from ezdxf import DXFError                                      # noqa: E402
from linesplan.dxfio import Drawing                             # noqa: E402

EXIT = dict(complete=0, blocked=4, failed=1)
INK, PAPER, BOX = np.array([50, 50, 50], np.uint8), np.array([255, 255, 255], np.uint8), np.array([20, 90, 200], np.uint8)
MIN_TEXT_PX = 5                  # 字不到这么高（像素）就不画，只数着
MAX_TEXTS = 6000                 # preview.json 里最多列这么多条文字
FONT_ROWS, FONT_COLS = 7, 5
# 5×7 点阵字（每个字 7 行，每行 5 位，高位在左）
FONT = {"0": (0b01110, 0b10001, 0b10011, 0b10101, 0b11001, 0b10001, 0b01110), "1": (0b00100, 0b01100, 0b00100, 0b00100, 0b00100, 0b00100, 0b01110),
        "2": (0b01110, 0b10001, 0b00001, 0b00010, 0b00100, 0b01000, 0b11111), "3": (0b11111, 0b00010, 0b00100, 0b00010, 0b00001, 0b10001, 0b01110),
        "4": (0b00110, 0b01010, 0b10010, 0b10010, 0b11111, 0b00010, 0b00010), "5": (0b11111, 0b10000, 0b11110, 0b00001, 0b00001, 0b10001, 0b01110),
        "6": (0b00110, 0b01000, 0b10000, 0b11110, 0b10001, 0b10001, 0b01110), "7": (0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b01000, 0b01000),
        "8": (0b01110, 0b10001, 0b10001, 0b01110, 0b10001, 0b10001, 0b01110), "9": (0b01110, 0b10001, 0b10001, 0b01111, 0b00001, 0b00010, 0b01100),
        "A": (0b01110, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001), "B": (0b11110, 0b10001, 0b10001, 0b11110, 0b10001, 0b10001, 0b11110),
        "C": (0b01110, 0b10001, 0b10000, 0b10000, 0b10000, 0b10001, 0b01110), "D": (0b11100, 0b10010, 0b10001, 0b10001, 0b10001, 0b10010, 0b11100),
        "E": (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b11111), "F": (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b10000),
        "G": (0b01110, 0b10001, 0b10000, 0b10111, 0b10001, 0b10001, 0b01111), "H": (0b10001, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001),
        "I": (0b01110, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0b01110), "J": (0b00111, 0b00010, 0b00010, 0b00010, 0b00010, 0b10010, 0b01100),
        "K": (0b10001, 0b10010, 0b10100, 0b11000, 0b10100, 0b10010, 0b10001), "L": (0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b11111),
        "M": (0b10001, 0b11011, 0b10101, 0b10101, 0b10001, 0b10001, 0b10001), "N": (0b10001, 0b11001, 0b10101, 0b10011, 0b10001, 0b10001, 0b10001),
        "O": (0b01110, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01110), "P": (0b11110, 0b10001, 0b10001, 0b11110, 0b10000, 0b10000, 0b10000),
        "Q": (0b01110, 0b10001, 0b10001, 0b10001, 0b10101, 0b10010, 0b01101), "R": (0b11110, 0b10001, 0b10001, 0b11110, 0b10100, 0b10010, 0b10001),
        "S": (0b01111, 0b10000, 0b10000, 0b01110, 0b00001, 0b00001, 0b11110), "T": (0b11111, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100),
        "U": (0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01110), "V": (0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01010, 0b00100),
        "W": (0b10001, 0b10001, 0b10001, 0b10101, 0b10101, 0b11011, 0b10001), "X": (0b10001, 0b10001, 0b01010, 0b00100, 0b01010, 0b10001, 0b10001),
        "Y": (0b10001, 0b10001, 0b01010, 0b00100, 0b00100, 0b00100, 0b00100), "Z": (0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b10000, 0b11111),
        "-": (0, 0, 0, 0b11111, 0, 0, 0), ".": (0, 0, 0, 0, 0, 0b01100, 0b01100), "/": (0b00001, 0b00010, 0b00010, 0b00100, 0b01000, 0b01000, 0b10000),
        ":": (0, 0b01100, 0b01100, 0, 0b01100, 0b01100, 0), "#": (0b01010, 0b01010, 0b11111, 0b01010, 0b11111, 0b01010, 0b01010),
        "(": (0b00010, 0b00100, 0b01000, 0b01000, 0b01000, 0b00100, 0b00010), ")": (0b01000, 0b00100, 0b00010, 0b00010, 0b00010, 0b00100, 0b01000),
        "+": (0, 0b00100, 0b00100, 0b11111, 0b00100, 0b00100, 0), "%": (0b11001, 0b11010, 0b00010, 0b00100, 0b01000, 0b01011, 0b10011)}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def segments(d):
    """模型空间里的全部线段（图纸坐标）：直线、多段线和曲线拉直以后的每一段、尺寸标注块里的线。返回 4 个等长的数组。"""
    X0, Y0, X1, Y1 = [], [], [], []
    for y, a, b, _ in d.hlines:
        X0.append(a); Y0.append(y); X1.append(b); Y1.append(y)
    for x, a, b, _ in d.vlines:
        X0.append(x); Y0.append(a); X1.append(x); Y1.append(b)
    for a, b, _ in d.dlines:
        X0.append(a[0]); Y0.append(a[1]); X1.append(b[0]); Y1.append(b[1])
    for c in d.curves:
        p = np.asarray(c["pts"], float)
        if len(p) >= 2:
            X0.append(p[:-1, 0]); Y0.append(p[:-1, 1]); X1.append(p[1:, 0]); Y1.append(p[1:, 1])
    for dim in d.dims:                                            # 尺寸标注的线、箭头在它的块里
        try:
            blk = d.doc.blocks.get(d.msp.entitydb.get(dim["handle"]).dxf.geometry)
        except Exception:                                         # noqa: BLE001 —— 画不出标注的线不影响别的
            continue
        for ve in (blk or []):
            if ve.dxftype() == "LINE":
                a, b = ve.dxf.start, ve.dxf.end
                X0.append(a.x); Y0.append(a.y); X1.append(b.x); Y1.append(b.y)
    cat = lambda parts: np.concatenate([np.atleast_1d(np.asarray(p, float)).ravel() for p in parts]) if parts else np.zeros(0)
    return cat(X0), cat(Y0), cat(X1), cat(Y1)


class Canvas:
    """一张 RGB 点阵图：像素坐标，y 向下。"""
    def __init__(self, width, height, window):
        self.w, self.h = int(width), int(height)
        x0, y0, x1, y1 = window
        self.k = (self.w - 1) / (x1 - x0)                        # 每个图纸单位多少像素（x、y 同一个比例时高度由它定）
        self.x0, self.y1 = x0, y1
        self.img = np.empty((self.h, self.w, 3), np.uint8)
        self.img[:] = PAPER

    def px(self, x, y):
        return (np.asarray(x, float) - self.x0) * self.k, (self.y1 - np.asarray(y, float)) * self.k

    def line(self, x0, y0, x1, y1, color=INK, budget=4_000_000):
        """画一批线段（像素坐标）：沿线每个像素落一个点。一批的点数不超过 budget，免得大图一次占太多内存。"""
        x0, y0, x1, y1 = (np.asarray(a, float) for a in (x0, y0, x1, y1))
        n = np.maximum(1, np.ceil(np.maximum(np.abs(x1 - x0), np.abs(y1 - y0)))).astype(np.int64) + 1
        start = 0
        while start < len(n):
            stop = start + int(np.searchsorted(np.cumsum(n[start:]), budget, side="right")) or 1      # 至少画一段
            m, nn = slice(start, stop), n[start:stop]
            k = np.arange(int(nn.sum())) - np.repeat(np.cumsum(nn) - nn, nn)         # 每段里的第几个点
            t = k / np.repeat(nn - 1, nn)
            ix = np.rint(np.repeat(x0[m], nn) + t * np.repeat(x1[m] - x0[m], nn)).astype(np.int64)
            iy = np.rint(np.repeat(y0[m], nn) + t * np.repeat(y1[m] - y0[m], nn)).astype(np.int64)
            ok = (ix >= 0) & (ix < self.w) & (iy >= 0) & (iy < self.h)
            self.img[iy[ok], ix[ok]] = color
            start = stop

    def rect(self, x0, y0, x1, y1, color=BOX):
        self.line([x0, x1, x1, x0], [y0, y0, y1, y1], [x1, x1, x0, x0], [y0, y1, y1, y0], color)

    def text(self, s, x, y, size=1, color=(0, 0, 0)):
        """在 (x, y)（像素，左上角）画一串 ASCII 字，每个字 5×7，放大 size 倍。字库里没有的字符画成空格。返回画了多宽。"""
        color = np.array(color, np.uint8)
        for i, ch in enumerate(s.upper()):
            rows = FONT.get(ch, (0,) * FONT_ROWS)
            for r, bits in enumerate(rows):
                for c in range(FONT_COLS):
                    if bits >> (FONT_COLS - 1 - c) & 1:
                        self.img[max(0, y + r * size):y + (r + 1) * size, max(0, x + (6 * i + c) * size):x + (6 * i + c + 1) * size] = color
        return (6 * len(s) - 1) * size


def anchor(t):
    """一个文字的左下角（图纸坐标）：按它的对齐方式把锚点挪过去。"""
    w = len(t.text) * t.h * (1.0 if any(ord(ch) > 127 for ch in t.text) else 0.6)
    a = t.align.upper()
    dx = -0.5 * w if "CENTER" in a else -w if "RIGHT" in a else 0.0
    dy = -0.5 * t.h if "MIDDLE" in a else -t.h if "TOP" in a else 0.0
    rot = float(t.rot or 0.0) % 360.0
    if abs(rot - 90.0) < 1.0:                                    # 竖着写的字：沿 y 向上
        return (t.x + dy, t.y - dx), 90, w
    return (t.x + dx, t.y + dy), 0, w


def png_bytes(img):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    h, w, _ = img.shape
    raw = np.zeros((h, w * 3 + 1), np.uint8)
    raw[:, 1:] = img.reshape(h, w * 3)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw.tobytes(), 6)) + chunk(b"IEND", b"")


def render(d, window=None, width=2400):
    """画一张图。window 是图纸坐标的 (x0, y0, x1, y1)；不给就取全图的范围。返回 (PNG 字节, 记录字典)。"""
    X0, Y0, X1, Y1 = segments(d)
    if not len(X0) and not d.texts:
        raise ValueError("图的模型空间里没有可画的线和文字")
    xs = [X0, X1] if len(X0) else []
    ys = [Y0, Y1] if len(Y0) else []
    if d.texts:
        xs.append([t.x for t in d.texts]); ys.append([t.y for t in d.texts])
    both = [np.concatenate([np.ravel(a) for a in xs]), np.concatenate([np.ravel(a) for a in ys])]
    if window is None:
        x0, x1, y0, y1 = float(both[0].min()), float(both[0].max()), float(both[1].min()), float(both[1].max())
        mx, my = 0.02 * (x1 - x0), 0.02 * (y1 - y0)
        window = (x0 - mx, y0 - my, x1 + mx, y1 + my)
    wx0, wy0, wx1, wy1 = (float(v) for v in window)
    if not (wx1 > wx0 and wy1 > wy0):
        raise ValueError("--window 要给 x0 y0 x1 y1，而且 x1 大于 x0、y1 大于 y0")
    k = (int(width) - 1) / (wx1 - wx0)
    cv = Canvas(int(width), max(2, int(round((wy1 - wy0) * k)) + 1), window)
    cv.line(*cv.px(X0, Y0), *cv.px(X1, Y1))
    rows, skipped = [], 0
    for i, t in enumerate(sorted(d.texts, key=lambda t: (-t.y, t.x)), 1):     # 自上而下、自左向右编号
        if not (wx0 <= t.x <= wx1 and wy0 <= t.y <= wy1) or not t.text.strip():
            continue
        hpx = t.h * cv.k
        if hpx < MIN_TEXT_PX:
            skipped += 1
            continue
        (ax, ay), rot, w = anchor(t)
        px, py = cv.px(ax, ay)
        row = dict(id=i, text=t.text, px=[int(round(px)), int(round(py))], height_px=round(hpx, 1), rotation=rot, handle=t.handle, drawn="ascii")
        if all(32 <= ord(ch) < 127 for ch in t.text) and rot == 0:
            cv.text(t.text, int(round(px)), int(round(py - hpx)), size=max(1, int(round(hpx / FONT_ROWS))))
        else:
            wp, hp = (hpx, w * cv.k) if rot == 90 else (w * cv.k, hpx)      # 竖着写的字：宽高互换
            x_, y_ = int(round(px - (0 if rot == 0 else wp))), int(round(py - (hp if rot == 0 else 0)))
            cv.rect(max(0, x_), max(0, y_), min(cv.w - 1, x_ + wp), min(cv.h - 1, y_ + hp))
            cv.text(str(i), max(0, x_), max(0, y_ - FONT_ROWS - 1))          # 编号写在框的左上角上方；内容在 preview.json 里
            row.update(drawn="box", box_px=[x_, y_, int(wp), int(hp)])
        rows.append(row)
    info = dict(window=[wx0, wy0, wx1, wy1], width=cv.w, height=cv.h, units_per_px=round(1.0 / cv.k, 6),
                segments=int(len(X0)), texts_total=len(d.texts), texts_listed=len(rows), texts_too_small=skipped,
                texts=rows[:MAX_TEXTS])
    return png_bytes(cv.img), info


def main(argv=None):
    p = argparse.ArgumentParser(description="图纸预览：把 DXF（DWG）的模型空间画成 PNG，给智能体和人看图", formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("drawing", type=Path)
    p.add_argument("--out", type=Path, required=True, help="输出目录（必须是新目录）")
    p.add_argument("--width", type=int, default=2400, help="图的宽度（像素），缺省 2400；高度按窗口的长宽比定")
    p.add_argument("--window", type=float, nargs=4, default=None, metavar=("X0", "Y0", "X1", "Y1"), help="只画图纸坐标的这一块")
    p.add_argument("--oda", help="DWG 转换器（ODA File Converter 可执行文件）；不给就用本机 dwg2dxf")
    p.add_argument("--bigfont", help="图上大字体转义文字（\\M+nXXXX）用的编码，例如 gb18030；不给就自己挑")
    a = p.parse_args(argv)
    if not 200 <= a.width <= 8000:
        p.error("--width 要写在 200 到 8000 之间")
    if a.window is not None and not (a.window[2] > a.window[0] and a.window[3] > a.window[1]):
        p.error("--window 要给 x0 y0 x1 y1，而且 x1 大于 x0、y1 大于 y0")
    src, out = a.drawing.resolve(strict=True), a.out.resolve()
    if src.suffix.lower() not in (".dxf", ".dwg"):
        p.error("输入必须是一个 DXF 或 DWG 文件")
    if out.exists() or out.is_relative_to(src.parent):
        p.error("输出目录必须是新的，并且在输入目录以外")
    out.mkdir(parents=True)
    rec = dict(schema="drawing-preview/1", status="failed", engineering_approved=False, formal_calculation_authorized=False,
               drawing=dict(file=src.name, sha256=sha256(src)))
    try:
        dxf, adapter = convert(src, out, a.oda)
        d = Drawing(dxf, bigfont=a.bigfont)
        png, info = render(d, a.window, a.width)
    except (OSError, ValueError, DXFError) as exc:              # 图读不了：输入的问题，写明原因
        rec.update(status="blocked", error=dict(type=type(exc).__name__, message=str(exc)))
        (out / "preview.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(dict(output=str(out / "preview.json"), status="blocked", exit=EXIT["blocked"], error=rec["error"]), ensure_ascii=False))
        return EXIT["blocked"]
    except Exception:                                            # noqa: BLE001 —— 失败也留下现场
        (out / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        print(json.dumps(dict(output=str(out / "error.log"), status="failed", exit=EXIT["failed"]), ensure_ascii=False))
        return EXIT["failed"]
    (out / "preview.png").write_bytes(png)
    rec.update(status="complete", image=info, conversion=adapter, text_encoding=d.text_encoding,
               note="中文等非 ASCII 文字画成蓝框加编号，内容见 texts；字太小的不画（texts_too_small）。这是给人看的预览，不是成果，不用于量尺寸。")
    (out / "preview.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(dict(output=str(out / "preview.png"), status="complete", exit=EXIT["complete"],
                          **{k: info[k] for k in ("width", "height", "segments", "texts_listed", "texts_too_small")}), ensure_ascii=False))
    return EXIT["complete"]


if __name__ == "__main__":
    raise SystemExit(main())
