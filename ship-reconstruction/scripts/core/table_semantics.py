"""型值表里文字的语义：表头、站号、格子里的数各是什么意思。整船路径（linesplan/table.py）和历史链（s2lib/tables.py、cad_input.py）
都从这里取表头的含义——表头文字只在这一个地方解释。

规矩：
1. 隔着空白的两个数字不拼成一个数：“WL1 0.750m” 是水线编号 1、高度 0.750 米，不是 10.75 米。
2. 站号、水线编号是没有量纲的编号；纵向位置、水线高度是带单位的量。文字里写了单位才知道是多少米；没写单位时只记下编号，
   它的单位由别处的证据定（图上的线、说明文字）。
3. 每种读法记下依据的是哪几个字；读不出来、或者两种读法定不下来时写明原因，不猜。

这里只看文字，不看图。不含船名、图元句柄、坐标常数。"""
import re
import unicodedata

SCHEMA = "table-label-semantics/1"
NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
_NUMBER = re.compile(NUM)
_TOKEN = re.compile(r"\s+|(?P<num>[+-]?(?:\d+(?:\.\d*)?|\.\d+))|(?P<lat>[a-z]+)|(?P<other>[^\W\d_]+)|(?P<sym>\S)")
_GROUPED = re.compile(r"[+-]?\d{1,3}(?:[ \u202f\xa0,]\d{3})+(?:\.\d+)?")
_UNITS = {"mm": "mm", "cm": "cm", "dm": "dm", "m": "m", "毫米": "mm", "公厘": "mm", "厘米": "cm", "公分": "cm", "分米": "dm", "米": "m", "公尺": "m"}
TO_M = {"mm": 0.001, "cm": 0.01, "dm": 0.1, "m": 1.0}

# 认识的词：左边是英文单词（整个词），右边是汉字（出现在词里就算）。两家原有的写法都在这里，只增不删。
_STATION = ({"st", "sta", "station", "fr", "frame"}, ("站号", "站位", "肋位", "肋骨", "肋号"))
_X = ({"x", "longitudinal", "position"}, ("纵向位置", "纵向坐标", "纵坐标", "纵位置", "纵向", "纵距", "位置", "坐标", "距艉", "距首", "距中"))
_ITEM = ({"item", "field"}, ("项目", "名称", "内容", "字段"))
_WL = ({"wl", "waterline"}, ("水线",))
_BL = ({"bl", "baseline"}, ("基线", "底线", "龙骨线"))
_BOTTOM = ({"keel"}, ("船底", "中线高", "基线高"))
_DECK = ({"deck"}, ("甲板", "舷顶"))
_HALF = ({"half", "breadth"}, ("半宽", "宽值"))
_HEIGHT = ({"height"}, ("高度", "高值"))
_BUTTOCK = ({"buttock", "but", "b"}, ("剖",))
AXIS_KINDS = ("station", "station_x")                     # 站号这一条轴的两种含义：编号、纵向坐标
FIELD_KINDS = ("wl", "bl", "bottom", "deck", "deck_y", "deck_z", "buttock")


def read_number(text):
    """格子里的文字是不是一个数。是一个数：返回 (数值, 读法或 None)；不是：返回 (None, 原因)。
    一个数就是一段连着写的数字（可以带正负号、小数点，小数点前可以没有 0：“.400”）。隔着空白或逗号的两组数字不拼成一个数，
    只有千分位的分组写法（1 250、12,500：第一组不超过三位，后面每组恰好三位）按一个数读，并在读法里写明。"""
    s = unicodedata.normalize("NFKC", str(text)).replace("−", "-").strip()
    if not s:
        return None, "空格"
    if _NUMBER.fullmatch(s):
        return float(s), None
    m = _GROUPED.fullmatch(s)
    if m:
        return float(re.sub(r"[ \u202f\xa0,]", "", s)), "千分位分组写法"
    m = re.fullmatch(r"([+-])\s+((?:\d+(?:\.\d*)?|\.\d+))", s)
    if m:
        return float(m[1] + m[2]), "正负号和数字分开写"
    parts = _NUMBER.findall(s)
    if len(parts) > 1:
        return None, f"格子里有 {len(parts)} 个数字（{'、'.join(parts)}），没有说明是一个数还是几个数"
    return None, "不是数字"


def metres(value, unit):
    """带单位的数换算成米；单位不认识或没有数时返回 None。"""
    return value * TO_M[unit] if value is not None and unit in TO_M else None


class _Tok:
    __slots__ = ("kind", "text", "gap", "value")

    def __init__(self, kind, text, gap):
        self.kind, self.text, self.gap = kind, text, gap
        self.value = float(text) if kind == "num" else None


def _lex(text):
    """把文字拆成一个个记号：数、英文单词、汉字、单位、符号。gap 记这个记号前面是不是隔着空白。
    全角的字符换成半角的；W.L.、W/L 这种点、斜线隔开的缩写合成一个词。"""
    s = unicodedata.normalize("NFKC", str(text)).casefold()
    s = re.sub(r"(?<=[a-z])[./](?=[a-z])", "", s)
    s = re.sub(r"(?<=[a-z])\.(?=\d)", "", s)             # W.L.500、ST.2 里的点：缩写后面的点，不是小数点
    toks, gap = [], True
    for m in _TOKEN.finditer(s):
        if m.lastgroup is None:
            gap = True
            continue
        toks.append(_Tok(m.lastgroup, m.group(0), gap))
        gap = False
    out = []
    for i, t in enumerate(toks):                           # 单位：数后面紧跟的（中间可以有空格），或者括号里单独写的
        before = toks[i - 1] if i else None
        after = toks[i + 1] if i + 1 < len(toks) else None
        after_number = before is not None and before.kind == "num"
        enclosed = before is not None and before.kind == "sym" and before.text == "(" and after is not None and after.text == ")"
        if t.kind == "lat" and t.text in _UNITS and (after_number or enclosed):
            t.kind = "unit"
        elif t.kind == "other" and after_number and (u := _cjk_unit(t.text)):   # “750毫米高”：汉字里开头的是单位
            out.append(_Tok("unit", u, t.gap))
            if t.text[len(u):]:
                out.append(_Tok("other", t.text[len(u):], False))
            continue
        out.append(t)
    return out


def _cjk_unit(s):
    """一串汉字是不是以单位开头（“米”“毫米”“厘米”……）：是就返回那个单位，不是返回 None。"""
    return next((u for u in ("毫米", "公厘", "厘米", "公分", "分米", "公尺", "米") if s.startswith(u)), None)


def _quantities(toks):
    """文字里的数，各带它后面的单位（没有就 None）。返回 [(数值, 单位, 前面隔着空白, 原字)]。"""
    out = []
    for i, t in enumerate(toks):
        if t.kind != "num":
            continue
        unit = toks[i + 1].text if i + 1 < len(toks) and toks[i + 1].kind == "unit" else None
        out.append((t.value, unit, t.gap, t.text))
    return out


def read_label(text):
    """一段表头文字的意思。返回：
    kind      station（站号）/ station_x（纵向坐标）/ wl / bl / bottom / deck / deck_y / deck_z / buttock / half（半宽值的分块标题）/
              height（高度值的分块标题）/ corner（表头的角格）/ number（光一个数）/ quantity（带单位的数）/ numbers（几个数）/ blank / unknown
    id        编号（没有量纲）：站号、水线号、纵剖线的号。定不下来是 None
    value, unit   文字里带单位的那个数和它的单位（水线高度、纵向位置……）；没有就是 None
    free_unit 括号里单独写的单位（“纵向位置(m)”“半宽值(mm)”）：这条轴、这个分块里的数的单位
    numbers    文字里的每个数 [数值, 单位, 前面隔着空白, 原字]
    how        这么读的依据；rejected 想过、否决了的读法和原因"""
    toks = _lex(text)
    qs = _quantities(toks)
    lat = [t.text for t in toks if t.kind == "lat"]
    cjk = "".join(t.text for t in toks if t.kind == "other")

    def has(words):
        return any(w in lat for w in words[0]) or any(c in cjk for c in words[1])

    r = dict(schema=SCHEMA, raw=str(text), kind="unknown", id=None, value=None, unit=None, free_unit=None,
             numbers=[list(q) for q in qs], how="", rejected=[])
    if not toks:
        r.update(kind="blank", how="空格")
        return r
    free = [t.text for i, t in enumerate(toks) if t.kind == "unit" and not (i and toks[i - 1].kind == "num")]
    unit_ = [q for q in qs if q[1] is not None]
    station, x, item = has(_STATION) or cjk == "站", has(_X), has(_ITEM)
    raised = any(c in cjk for c in ("中线高", "基线高"))      # 船底抬高量（“基线高”里虽然有“基线”两个字，说的是船底高度）
    bl = has(_BL) and not raised
    bottom = not bl and (raised or has(_BOTTOM) or cjk == "底")
    wl, deck = has(_WL), has(_DECK)
    half, height, buttock = has(_HALF), has(_HEIGHT), has(_BUTTOCK) and bool(qs)
    group, field = half or height, wl or bl or bottom or deck or buttock
    tail_half = cjk.endswith(("半宽", "半宽值"))                # “……半宽”：这一列印的是半宽——“船底半宽”“甲板半宽”“500高半宽”
    tail_height = not tail_half and cjk.endswith(("高", "高度", "高度值", "高值"))   # “……高”：这一列印的是高度——“甲板高”“船底高度”
    if free:
        r["free_unit"] = _UNITS[free[0]]
    if station and (item or group or field):
        r.update(kind="corner", how="表头的角格：既写着站号，又写着项目")
    elif (x or (station and unit_)) and not field:
        r.update(kind="station_x", how="纵向坐标" + ("（表头里写了单位）" if free or unit_ else ""))
        if unit_:
            r.update(value=unit_[0][0], unit=_UNITS[unit_[0][1]])
    elif station:
        r.update(kind="station", how="站号（没有量纲的编号）")
        if qs and not unit_:
            r["id"] = qs[0][0]
    elif tail_half and len(qs) == 1 and not unit_ and "高" in cjk:    # “500高半宽”：高度 500 处的半宽，就是一条水线
        r.update(kind="wl", id=qs[0][0], how=f"“{qs[0][3]}高半宽”：这个高度上的半宽，按水线读")
    elif tail_half and (deck or bl or bottom):                        # “甲板半宽”“船底半宽”“基线半宽”：那一条线的半宽（船底那一条就是平底边线）
        r.update(kind="deck_y" if deck else "bl", how="甲板边线的半宽" if deck else "平底边线的半宽")
    elif tail_half and buttock:
        r["kind"] = "buttock"
        _compound(r, qs, "纵剖线", "半宽")
    elif tail_height and deck:
        r.update(kind="deck_z", how="甲板边线的高度")
    elif tail_height and (bl or bottom):
        r.update(kind="bottom", how="船底高度")
    elif wl:
        r["kind"] = "wl"
        _compound(r, qs, "水线", "高度")
    elif bl:
        r.update(kind="bl", how="基线、平底边线")
        if unit_:
            r.update(value=unit_[0][0], unit=_UNITS[unit_[0][1]])
    elif bottom:
        r.update(kind="bottom", how="船底高度")
    elif deck:
        r.update(kind="deck_z" if height and not half else "deck_y" if half and not height else "deck",
                 how="甲板边线" + ("的高度" if height and not half else "的半宽" if half and not height else ""))
    elif buttock:
        r["kind"] = "buttock"
        _compound(r, qs, "纵剖线", "半宽")
    elif half and not height:
        r.update(kind="half", how="分块标题：半宽值")
    elif height and not half:
        r.update(kind="height", how="分块标题：高度值")
    elif not lat and not cjk and qs:
        if len(qs) == 1:
            r.update(kind="quantity" if unit_ else "number", id=qs[0][0])
            if unit_:
                r.update(value=qs[0][0], unit=_UNITS[qs[0][1]])
            r["how"] = "光一个数" + ("，带单位" if unit_ else "")
        else:
            r.update(kind="numbers", how="几个数挨着写，没说各是什么")
            _reject_joined(r, "几个数")
    else:
        r["how"] = "表头的字不在认识的词里"
    return r


def _compound(r, qs, what, quantity):
    """“编号”和“带单位的量”写在一起的表头（“WL1 0.750m”“750WL”“WL750mm”）。一个数：它就是编号，带了单位就同时是那个量；
    两个数、其中恰好一个带单位：不带单位的是编号，带单位的是量；别的情况定不下来，写明原因。"""
    if not qs:
        r["how"] = f"只有“{what}”，没有编号"
        return
    bare, with_unit = [q for q in qs if q[1] is None], [q for q in qs if q[1] is not None]
    if len(qs) == 1:
        v, u = qs[0][0], qs[0][1]
        r["id"] = v
        if u:
            r.update(value=v, unit=_UNITS[u], how=f"{what}编号 {v:g}，也就是{quantity} {v:g} {u}")
        else:
            r["how"] = f"{what}编号 {v:g}（没写单位：{quantity}的单位另找证据）"
    elif len(with_unit) == 1:
        v, u = with_unit[0][0], with_unit[0][1]
        r.update(id=bare[0][0], value=v, unit=_UNITS[u], how=f"{what}编号 {bare[0][0]:g}，{quantity} {v:g} {u}")
        _reject_joined(r, quantity)
    else:
        r["how"] = "定不下来"
        r["rejected"].append(dict(reading=f"{what}编号 {bare[0][0]:g}、{quantity} {qs[-1][0]:g}" if len(bare) == 2 else "",
                                  reason=f"两个数都没有单位（或者都带单位），分不清哪个是{what}编号、哪个是{quantity}"))


def _reject_joined(r, quantity):
    """把隔着的几个数字拼成一个数的读法（以前去空白后的读法）：记成否决，写明原因。"""
    nums = [q for q in r["numbers"]]
    if len(nums) < 2 or not any(q[2] for q in nums[1:]):
        return
    joined = "".join(q[3] for q in nums)
    r["rejected"].append(dict(reading=f"把 {' 和 '.join(q[3] for q in nums)} 拼成一个数 {joined}", reason=f"两个数字之间隔着空白，不是一个数；各自跟着的字说明了它是什么（编号、带单位的{quantity}）"))


def axis_kind(label):
    """一条候选的站号轴，看它的表头：axis（站号、空格、光一个数）/ coordinate（纵向坐标）/ field（表头写的是水线、甲板……不是站号）。"""
    k = read_label(label)["kind"]
    return "coordinate" if k == "station_x" else "field" if k in FIELD_KINDS or k in ("half", "height") else "axis"


def station_positions(stations, xs):
    """型值表里的纵向位置和站号对不对得上。stations：各站的站号；xs：各站的纵向位置（米，缺的是 None）。
    现在的搭法按等站距（位置 = 原点 + 站距 × 站号），所以逐站核：位置 = a + b × 站号，离这条直线最远多少。
    返回 dict(n=点数, ok=对得上没有, reason=对不上的原因, spacing_m=b, origin_m=a, max_dev_mm=最远的偏差，抹掉百万分之一毫米以下的舍入)；点数不足 3 时 ok 是 None。"""
    pts = [(float(s), float(x)) for s, x in zip(stations, xs) if x is not None]
    n = len(pts)
    if n < 3 or len({s for s, _ in pts}) < 3:
        return dict(n=n, ok=None, reason="型值表里的纵向位置不足 3 个，核不了", spacing_m=None, origin_m=None, max_dev_mm=None)
    sm, xm = sum(s for s, _ in pts) / n, sum(x for _, x in pts) / n
    ss = sum((s - sm) ** 2 for s, _ in pts)
    b = sum((s - sm) * (x - xm) for s, x in pts) / ss
    a = xm - b * sm
    dev = round(max(abs(x - (a + b * s)) for s, x in pts), 9)
    tol = 0.0015 + 1e-6 * max(abs(x) for _, x in pts)
    return dict(n=n, ok=dev <= tol, reason=None if dev <= tol else f"型值表的纵向位置和站号不成等距（按位置 = {a:g} + {b:g} × 站号，最远差 {dev * 1000:.1f} 毫米）",
                spacing_m=b, origin_m=a, max_dev_mm=dev * 1000, tolerance_m=tol)
