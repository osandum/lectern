"""`xychart-beta` (and `xychart`): source -> axes and series -> Scene.

A chart needs none of the graph machinery: mermaid lays it out on a fixed
canvas (700 x 500 unless the config says otherwise), cutting a band off
the top for the title, one off the bottom for the x axis and one off the
left for the y axis, and giving the plot what is left. A horizontal chart is not that one
turned: its x axis goes down the left, categories from the top but numbers
from the bottom, and its y axis along the top, under the title. This copies that
arithmetic (`Orchestrator`, `BaseAxis`, d3's band and linear scales and
their ticks) so a chart lands in the proportions GitHub's does, measured
in Lectern's own font.

The parser is not a regex per line, unlike the other line-oriented
families. Two things in mermaid's xychart lexer rule that out. It skips
whitespace *inside* unquoted text and its parser glues the words back
together without it, so `x-axis [Jun 14, Jul 1]` has the categories
`Jun14` and `Jul1` -- on GitHub too. And it is stateful across lines:
which rules apply (whether `12` is a number or part of a name, whether
`[` opens categories or data) depends on the states earlier statements
pushed, and a `;` ends a statement without popping one. So `_lex` is
mermaid's compiled lexer, rule for rule, and `_Parser` its grammar
(`xychart.jison`) by hand, statement by statement and whole: anything it
doesn't match is a syntax error, as it is in mermaid. `_Db` then copies
`xychartDb`, which is where the meaning is decided -- the y range taken
from the data when none is given, a series cut to the categories, the
x positions of a series on a numeric axis.

What isn't drawn is refused, not dropped: data labels and turned x-axis
labels. The legend mermaid 11 draws for titled series is drawn, as its
`ChartLegend` does: right of the plot, out of the plot's width.
"""
import math
import re

import gi
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk

from . import scene as sc
from . import text as textlib
from .common import Invalid, Unsupported, front_matter, parse_init, preprocess

# -- mermaid's defaults (defaultConfig.xyChart), in its pixels --------------

WIDTH = 700.0
HEIGHT = 500.0
PLOT_RESERVED_PERCENT = 50.0
TITLE_PX = 20.0
TITLE_PAD = 10.0
LABEL_PX = 14.0             # tick labels
LABEL_PAD = 5.0
AXIS_TITLE_PX = 16.0
AXIS_TITLE_PAD = 5.0
TICK_LENGTH = 5.0
TICK_WIDTH = 2.0
AXIS_LINE_WIDTH = 2.0
LINE_WIDTH = 2.0            # a line series
POINT_LABEL_PX = 12.0       # `line [10 "label", ...]`
POINT_LABEL_OFFSET = 10.0
BAR_WIDTH_TO_TICK_WIDTH = 0.7
BAR_PADDING = 0.05
MAX_OUTER_PADDING = 0.2     # of the axis length, for the end labels' overhang
LEGEND_PX = 14.0
LEGEND_PAD = 10.0
LEGEND_MARKER = LEGEND_PX * 0.75            # a bar's square, a line's stroke length
LEGEND_MARKER_GAP = LEGEND_PX * 0.35        # between marker and title
LEGEND_ROW_GAP = LEGEND_PX * 0.5

# The plot colours of each mermaid theme (themes/theme-*.js), used in turn
# by the series that don't get one from `plotColorPalette`.
_THEME_PALETTES = {
    "default": "#ECECFF,#8493A6,#FFC3A0,#DCDDE1,#B8E994,#D1A36F,#C3CDE6,#FFB6C1,#496078,#F8F3E3",
    "base": "#FFF4DD,#FFD8B1,#FFA07A,#ECEFF1,#D6DBDF,#C3E0A8,#FFB6A4,#FFD74D,#738FA7,#FFFFF0",
    "dark": "#3498db,#2ecc71,#e74c3c,#f1c40f,#bdc3c7,#ffffff,#34495e,#9b59b6,#1abc9c,#e67e22",
    "forest": "#CDE498,#FF6B6B,#A0D2DB,#D7BDE2,#F0F0F0,#FFC3A0,#7FD8BE,#FF9A8B,#FAF3E0,#FFF176",
    "neutral": "#EEE,#6BB8E4,#8ACB88,#C7ACD6,#E8DCC2,#FFB2A8,#FFF380,#7E8D91,#FFD8B1,#FAF3E0",
}
# The neo and redux themes take theirs from base.
for _theme in ("neo", "neo-dark", "redux", "redux-dark", "redux-color", "redux-dark-color"):
    _THEME_PALETTES[_theme] = _THEME_PALETTES["base"]

# The themes whose colours follow the page: GitHub gives a chart that names
# no theme `default` on a light page and `dark` on a dark one.
_PAGE_THEMES = ("default", "dark")

# The largest canvas a chart's config may ask for, in mermaid's pixels.
# Mermaid takes any number; Lectern would size a widget, a print block and
# a clipboard image by it.
MAX_SIZE = 10000.0

# -- the lexer --------------------------------------------------------------

# mermaid's compiled xychart lexer: (pattern, action, token) per rule, in
# its order and numbering. `action` is "push:<state>", "pop" or None; a
# rule without a token is skipped. Rule 26 is a markdown-string rule that
# jison mangled into a pattern that can't match, so it is left out.
# The mermaid version the rules below were transcribed from; the test
# against recorded/xychart-lexer.json holds them to it.
MERMAID = "11.17.2"

# `\d` in JavaScript is ASCII; in Python it is any decimal digit.
_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
_RULES = {
    0: (r"%%(?!\{)[^\n]*", None, None),
    1: (r"[^\}]%%[^\n]*", None, None),
    2: (r"(\r?\n)", "pop", "NEWLINE"),
    3: (r"(\r?\n)", "pop", "NEWLINE"),
    4: (r"[\n\r]+", None, "NEWLINE"),
    5: (r"%%[^\n]*", None, None),
    6: (r"title\b", None, "title"),
    7: (r"accTitle\s*:\s*", "push:acc_title", "acc_title"),
    8: (r"[^\n]*", "pop", "acc_title_value"),
    9: (r"accDescr\s*:\s*", "push:acc_descr", "acc_descr"),
    10: (r"[^\n]*", "pop", "acc_descr_value"),
    11: (r"accDescr\s*\{\s*", "push:acc_descr_multiline", None),
    12: (r"\}", "pop", None),
    13: (r"[^\}]*", None, "acc_descr_multiline_value"),
    14: (r"xychart-beta\b", None, "XYCHART"),
    15: (r"xychart\b", None, "XYCHART"),
    16: (r"(?:vertical|horizontal)", None, "CHART_ORIENTATION"),
    17: (r"x-axis\b", "push:axis_data", "X_AXIS"),
    18: (r"y-axis\b", "push:axis_data", "Y_AXIS"),
    19: (r"\[", "push:axis_band_data", "["),
    20: (r"-->", None, "-->"),
    21: (r"line\b", "push:data", "LINE"),
    22: (r"bar\b", "push:data", "BAR"),
    23: (r"\[", "push:data_inner", "["),
    24: (_NUMBER, None, "NUMBER"),
    25: (r"\]", "pop", "]"),
    27: (r'["]', "push:string", None),
    28: (r'["]', "pop", None),
    29: (r'[^"]*', None, "STR"),
    30: (r"\[", None, "["),
    31: (r"\]", None, "]"),
    32: (r"[A-Za-z]+", None, "ALPHA"),
    33: (r":", None, "COLON"),
    34: (r"\+", None, "PLUS"),
    35: (r",", None, ","),
    36: (r"=", None, "EQUALS"),
    37: (r"\*", None, "MULT"),
    38: (r"#", None, "BRKT"),
    39: (r"[\_]", None, "UNDERSCORE"),
    40: (r"\.", None, "DOT"),
    41: (r"&", None, "AMP"),
    42: (r"-", None, "MINUS"),
    43: (r"[0-9]+", None, "NUM"),
    44: (r"\s+", None, None),
    45: (r";", None, "SEMI"),
    46: (r"\Z", None, "EOF"),
}
# Case-insensitive, as jison's lexer is, except rule 32's letters: in a
# JavaScript regex without the `u` flag, /[A-Za-z]/i stays ASCII, where
# Python's re.I would also take `ſ` and the Kelvin sign.
_COMPILED = {index: (re.compile(pattern, 0 if index == 32 else re.I), action, token)
             for index, (pattern, action, token) in _RULES.items()}
_TAIL = list(range(30, 47))
# The rules each state has active, as compiled (rule 26 left out).
_STATES = {
    "INITIAL": [0, 1, 4, 5, 6, 7, 9, 11, 14, 15, 16, 17, 18, 21, 22, 27] + _TAIL,
    "axis_data": [0, 1, 2, 4, 5, 6, 7, 9, 11, 14, 15, 16, 17, 18, 19, 20, 21, 22, 24, 27]
    + _TAIL,
    "axis_band_data": [0, 1, 4, 5, 6, 7, 9, 11, 14, 15, 16, 17, 18, 21, 22, 25, 27] + _TAIL,
    "data": [0, 1, 3, 4, 5, 6, 7, 9, 11, 14, 15, 16, 17, 18, 21, 22, 23, 27] + _TAIL,
    "data_inner": [0, 1, 4, 5, 6, 7, 9, 11, 14, 15, 16, 17, 18, 21, 22, 24, 25, 27] + _TAIL,
    "string": [28, 29],
    "acc_title": [8],
    "acc_descr": [10],
    "acc_descr_multiline": [12, 13],
}

# The tokens unquoted text is made of; the parser joins them with nothing
# between (`alphaNum`).
_TEXT_TOKENS = {"AMP", "NUM", "ALPHA", "PLUS", "EQUALS", "MULT", "DOT", "BRKT", "MINUS",
                "UNDERSCORE"}
_EOL = {"NEWLINE", "SEMI", "EOF"}


def _lex(source):
    """`source` as mermaid's lexer tokenizes it: [(token, text)]. Raises
    Invalid where mermaid's lexer stops."""
    tokens, stack, pos, done = [], ["INITIAL"], 0, False
    while not done:
        # As jison's lexer: at the end of the input one more rule may
        # match (`$`, or an empty string), and then lexing stops.
        done = pos >= len(source)
        for index in _STATES[stack[-1]]:
            pattern, action, token = _COMPILED[index]
            match = pattern.match(source, pos)
            if match:
                break
        else:
            if pos >= len(source):
                return tokens
            raise Invalid(f"unrecognized text {source[pos:pos + 10]!r}")
        if action == "pop":
            if len(stack) > 1:
                stack.pop()
        elif action:
            stack.append(action[5:])
        if token:
            tokens.append((token, match.group()))
        pos = match.end()
    return tokens


# -- the grammar ------------------------------------------------------------

class _Parser:
    """xychart.jison's grammar over the tokens, calling `_Db` where its
    actions do."""

    def __init__(self, tokens, db):
        self.tokens = tokens
        self.pos = 0
        self.db = db

    def peek(self):
        return self.tokens[self.pos][0] if self.pos < len(self.tokens) else None

    def take(self, *kinds):
        kind = self.peek()
        if kind not in kinds:
            found = self.tokens[self.pos][1] if kind else "the end"
            raise Invalid(f"syntax error at {found!r}")
        self.pos += 1
        return self.tokens[self.pos - 1][1]

    def parse(self):
        # start: eol start | XYCHART chartConfig? start | document
        while self.peek() in _EOL or self.peek() == "XYCHART":
            header = self.peek() == "XYCHART"
            self.pos += 1
            if header and self.peek() == "CHART_ORIENTATION":
                # Compared as written, as setOrientation does: the lexer
                # takes `HORIZONTAL`, and the chart stays vertical.
                self.db.set_orientation(self.take("CHART_ORIENTATION"))
        # document: statement*, each followed by any number of eols
        while self.peek() is not None:
            self.statement()
            while self.peek() in _EOL:
                self.pos += 1

    def statement(self):
        kind = self.peek()
        if kind == "title":
            self.pos += 1
            self.db.title = _sanitized(self.text())
        elif kind in ("X_AXIS", "Y_AXIS"):
            self.pos += 1
            self.axis(x=kind == "X_AXIS")
        elif kind in ("LINE", "BAR"):
            self.pos += 1
            title = self.text() if self.peek() != "[" else ""
            points = self.plot_data()
            (self.db.add_line if kind == "LINE" else self.db.add_bar)(title, points)
        elif kind == "acc_title":
            self.pos += 1
            self.take("acc_title_value")
        elif kind == "acc_descr":
            self.pos += 1
            self.take("acc_descr_value")
        else:
            self.take("acc_descr_multiline_value")

    def is_text(self):
        return self.peek() == "STR" or self.peek() in _TEXT_TOKENS

    def text(self):
        if self.peek() == "STR":
            return self.take("STR")
        words = [self.take(*_TEXT_TOKENS)]
        while self.peek() in _TEXT_TOKENS:
            words.append(self.take(*_TEXT_TOKENS))
        return "".join(words)

    def axis(self, x):
        titled = self.is_text()
        title = self.text() if titled else ""
        if not titled or self.peek() in ("[", "NUMBER"):
            if x and self.peek() == "[":
                self.pos += 1
                categories = [self.text()]
                while self.peek() == ",":
                    self.pos += 1
                    categories.append(self.text())
                self.take("]")
                self.db.set_x_band(categories)
            else:
                low = float(self.take("NUMBER"))
                self.take("-->")
                high = float(self.take("NUMBER"))
                (self.db.set_x_range if x else self.db.set_y_range)(low, high)
        (self.db.x if x else self.db.y)["title"] = _sanitized(title)

    def plot_data(self):
        self.take("[")
        points = [self.data_point()]
        while self.peek() == ",":
            self.pos += 1
            points.append(self.data_point())
        self.take("]")
        return points

    def data_point(self):
        value = float(self.take("NUMBER"))
        return value, (self.take("STR") if self.peek() == "STR" else "")


# Text mermaid would show other than as written: its sanitizer escapes
# `<` and `>`, and the renderer then draws the escape itself, while
# character references and their `#name;` spelling survive into the SVG
# encoded or decoded depending on where they appear.
_UNCLEAR_TEXT_RE = re.compile(r"[<>]|&#?\w+;|ﬂ°|¶ß")


def _sanitized(text):
    text = text.strip()
    if _UNCLEAR_TEXT_RE.search(text):
        raise Unsupported(f"text Lectern can't show as mermaid does: {text!r}")
    return text


# -- the database -----------------------------------------------------------

class _Db:
    """mermaid's xychartDb: what the statements leave behind."""

    def __init__(self, palette, dark_palette, orientation, title):
        self.palette = palette
        self.dark_palette = dark_palette    # for a dark page, or None
        self.orientation = orientation
        self.title = title
        self.x = {"type": "band", "title": "", "categories": []}
        self.y = {"type": "linear", "title": "", "min": math.inf, "max": -math.inf}
        self.plots = []
        self.has_x = self.has_y = False

    def set_orientation(self, orientation):
        self.orientation = "horizontal" if orientation == "horizontal" else "vertical"

    def set_x_band(self, categories):
        self.x = {"type": "band", "title": self.x["title"],
                  "categories": [_sanitized(c) for c in categories]}
        self.has_x = True

    def set_x_range(self, low, high):
        self.x = {"type": "linear", "title": self.x["title"], "min": low, "max": high}
        self.has_x = True

    def set_y_range(self, low, high):
        self.y = {"type": "linear", "title": self.y["title"], "min": low, "max": high}
        self.has_y = True

    def _with_categories(self, values):
        """transformDataWithoutCategory: each value paired with where it
        goes on the x axis."""
        if not values:
            return []
        if not self.has_x:
            low = min(self.x.get("min", math.inf), 1)
            high = max(self.x.get("max", -math.inf), len(values))
            self.set_x_range(low, high)
        if self.x["type"] == "band":
            values = values[:len(self.x["categories"])]
        if not self.has_y:
            self.y = {"type": "linear", "title": self.y["title"],
                      "min": min(self.y["min"], *values), "max": max(self.y["max"], *values)}
        if self.x["type"] == "band":
            return [[c, values[i] if i < len(values) else None]
                    for i, c in enumerate(self.x["categories"])]
        low, high = self.x["min"], self.x["max"]
        if len(values) == 1:
            return [[_js_number(low), values[0]]]
        step = (high - low) / (len(values) - 1)
        return [[_js_number(low + i * step), value] for i, value in enumerate(values)]

    def _add(self, plot):
        index = len(self.plots)
        plot.color = self.palette[index % len(self.palette)]
        if self.dark_palette:
            plot.dark_color = self.dark_palette[index % len(self.dark_palette)]
        self.plots.append(plot)

    def add_line(self, title, points):
        labels = [_sanitized(label) if label else "" for _value, label in points]
        plot = Plot("line", _sanitized(title),
                    self._with_categories([value for value, _label in points]))
        if any(labels):
            plot.point_labels = labels
        self._add(plot)

    def add_bar(self, title, points):
        self._add(Plot("bar", _sanitized(title),
                       self._with_categories([value for value, _label in points])))


# -- the model --------------------------------------------------------------

class Plot:
    __slots__ = ("kind", "title", "color", "dark_color", "data", "point_labels")

    def __init__(self, kind, title, data):
        self.kind = kind            # "line" or "bar"
        self.title = title
        self.color = None           # as written in the palette, e.g. "#d9534f"
        self.dark_color = None      # the theme's own for a dark page, if it has one
        self.data = data            # [[x, y]]: a category, or a number as mermaid spells it
        self.point_labels = None    # a line's per-point labels, if any are given


class XYChart:
    def __init__(self, title, orientation, x_axis, y_axis, plots, config):
        self.title = title
        self.orientation = orientation      # "vertical" or "horizontal"
        self.config = config                # mermaid's xyChart config, as given
        self.x_axis = x_axis        # {"type": "band", title, categories} or "linear", min, max
        self.y_axis = y_axis        # {"type": "linear", title, min, max}
        self.plots = plots
        self.width = _bounded(config, "width", WIDTH, MAX_SIZE)
        self.height = _bounded(config, "height", HEIGHT, MAX_SIZE)
        self.reserved = _bounded(config, "plotReservedSpacePercent", PLOT_RESERVED_PERCENT,
                                 100.0, allow_zero=True)
        self.show_title = bool(config.get("showTitle", True))
        self.x_config = _axis_config(config.get("xAxis"))
        self.y_config = _axis_config(config.get("yAxis"))

    def build_scene(self, measurer):
        return _Layout(self, measurer).scene()


def _bounded(config, key, default, high, allow_zero=False):
    """A size from the config: a finite number above 0 (or at it, with
    `allow_zero`) and at most `high`. Anything else is refused rather than
    laid out: a chart a billion pixels tall has nowhere to go."""
    if key not in config:
        return default
    value = config[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or not (0 <= value <= high) \
            or (value == 0 and not allow_zero):
        raise Unsupported(f"an xychart {key} of {value!r}")
    return float(value)


# What each axis shows, mermaid's defaults (XYChartAxisConfig).
_AXIS_SHOWS = ("showLabel", "showTick", "showAxisLine", "showTitle")


def _axis_config(config):
    """An axis's show switches (all on by default), from its config."""
    config = config if isinstance(config, dict) else {}
    return {key: bool(config.get(key, True)) for key in _AXIS_SHOWS}


def _merge(base, over):
    """cleanAndMerge: `over` deep-merged into `base`."""
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def read(source):
    """Mermaid source -> XYChart, as mermaid's parser and database read
    it, drawable or not. Raises Unsupported (Invalid where mermaid's
    parser refuses it too)."""
    matter = front_matter(source)
    # extractFrontMatter: `if (parsed.config)`, so a false one is none.
    front_config = matter.get("config") or {}
    if not isinstance(front_config, dict):
        raise Unsupported("front matter config that isn't a mapping")
    config = _merge(front_config, parse_init(source))
    chart_config = config.get("xyChart") if isinstance(config.get("xyChart"), dict) else {}
    theme_vars = config.get("themeVariables") if isinstance(config.get("themeVariables"), dict) \
        else {}
    theme_chart = theme_vars.get("xyChart") if isinstance(theme_vars.get("xyChart"), dict) else {}
    theme = config.get("theme")
    if not isinstance(theme, str) or theme not in _THEME_PALETTES:
        theme = "default"
    palette = theme_chart.get("plotColorPalette", _THEME_PALETTES[theme])
    if not isinstance(palette, str):
        raise Unsupported("a plotColorPalette that isn't a string")
    # extractFrontMatter: `if (parsed.title) title.toString()`. Only a
    # string is read here; an empty one, or none, is no title.
    title = matter.get("title")
    if title is not None and not isinstance(title, str):
        raise Unsupported("a front matter title that isn't a string")
    dark_palette = None
    if "plotColorPalette" not in theme_chart and theme in _PAGE_THEMES:
        dark_palette = _THEME_PALETTES["dark"].split(",")
    db = _Db([color.strip() for color in palette.split(",")], dark_palette,
             "horizontal" if chart_config.get("chartOrientation") == "horizontal" else "vertical",
             _sanitized(title or ""))
    _Parser(_lex(preprocess(source)), db).parse()
    return XYChart(db.title, db.orientation, db.x, db.y, db.plots, chart_config)


def parse(source):
    """Mermaid source -> an XYChart Lectern draws. Raises Unsupported for
    one it doesn't, and Invalid for one mermaid refuses, at parsing or
    at drawing (a chart with nothing to plot)."""
    chart = read(source)
    if not chart.plots:
        raise Invalid("no line or bar to plot")
    if chart.config.get("showDataLabel"):
        raise Unsupported("data labels")
    # Only labels along the bottom are turned, so only a vertical chart's
    # x labels, and only by an angle in [-90, 90]; any other is drawn level.
    rotation = (chart.config.get("xAxis") or {}).get("labelRotation", 0) \
        if isinstance(chart.config.get("xAxis"), dict) else 0
    if isinstance(rotation, (int, float)) and not isinstance(rotation, bool) \
            and rotation != 0 and -90 <= rotation <= 90 and chart.orientation == "vertical":
        raise Unsupported("turned x-axis labels")
    return chart


# -- numbers ----------------------------------------------------------------

def _js_number(value):
    """`value` as JavaScript's Number#toString spells it, which is how
    mermaid names the x position of a series on a numeric axis and labels
    a tick: `1`, not `1.0`; `1e-7`, not `1e-07`."""
    if value != value:
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    mantissa, _e, exponent = repr(abs(float(value))).partition("e")
    whole, _dot, fraction = mantissa.partition(".")
    exponent = int(exponent or 0)
    if whole != "0":
        point = len(whole) + exponent
    else:
        point = exponent - (len(fraction) - len(fraction.lstrip("0")))
    digits = (whole + fraction).lstrip("0").rstrip("0") or "0"
    count = len(digits)
    if count <= point <= 21:
        return sign + digits + "0" * (point - count)
    if 0 < point <= 21:
        return sign + digits[:point] + "." + digits[point:]
    if -6 < point <= 0:
        return sign + "0." + "0" * -point + digits
    power = point - 1
    power = ("+" if power > 0 else "-") + str(abs(power))
    return sign + digits[0] + ("." + digits[1:] if count > 1 else "") + "e" + power


def _tick_spec(start, stop, count):
    step = (stop - start) / max(0, count)
    power = math.floor(math.log10(step))
    error = step / 10 ** power
    factor = 10 if error >= math.sqrt(50) else 5 if error >= math.sqrt(10) \
        else 2 if error >= math.sqrt(2) else 1
    if power < 0:
        inc = 10 ** -power / factor
        i1, i2 = _js_round(start * inc), _js_round(stop * inc)
        if i1 / inc < start:
            i1 += 1
        if i2 / inc > stop:
            i2 -= 1
        inc = -inc
    else:
        inc = 10 ** power * factor
        i1, i2 = _js_round(start / inc), _js_round(stop / inc)
        if i1 * inc < start:
            i1 += 1
        if i2 * inc > stop:
            i2 -= 1
    if i2 < i1 and 0.5 <= count < 2:
        return _tick_spec(start, stop, count * 2)
    return i1, i2, inc


def _js_round(value):
    return math.floor(value + 0.5)


def ticks(start, stop, count=10):
    """d3's `ticks`: round values spanning [start, stop], about `count` of
    them, at a step of 1, 2 or 5 times a power of ten."""
    if start == stop:
        return [start]
    low, high = min(start, stop), max(start, stop)
    i1, i2, inc = _tick_spec(low, high, count)
    if i2 < i1:
        return []
    if inc < 0:
        return [(i1 + i) / -inc for i in range(i2 - i1 + 1)]
    return [(i1 + i) * inc for i in range(i2 - i1 + 1)]


# -- layout -----------------------------------------------------------------

class _Axis:
    """mermaid's BaseAxis with its band or linear scale, in the positions
    its charts use: "bottom" (x) and "left" (y) in a vertical one, "left"
    (x) and "top" (y) in a horizontal one."""

    def __init__(self, data, config, position, measure):
        self.data = data
        self.config = config        # its show switches (_axis_config)
        self.position = position
        self.measure = measure
        self.title = data["title"]
        self.range = (0.0, 10.0)
        self.outer = 0.0
        self.show_line = self.show_label = self.show_tick = self.show_title = False
        self.label_h = self.title_h = 0.0
        self.box = [0.0, 0.0, 0.0, 0.0]     # x, y, w, h

    def tick_values(self):
        if self.data["type"] == "band":
            return self.data["categories"]
        return ticks(self.data["min"], self.data["max"])

    def tick_texts(self):
        return [t if isinstance(t, str) else _js_number(t) for t in self.tick_values()]

    def label_size(self):
        sizes = [self.measure(text, LABEL_PX) for text in self.tick_texts()]
        return max((w for w, _h in sizes), default=0.0), max((h for _w, h in sizes), default=0.0)

    def scaled_range(self):
        return self.range[0] + self.outer, self.range[1] - self.outer

    def tick_distance(self):
        low, high = self.scaled_range()
        return abs(high - low) / max(1, len(self.tick_values()))

    def scale(self, value):
        """Where `value` lands on the axis, or None where mermaid's scale
        gives no number."""
        low, high = self.scaled_range()
        if self.data["type"] == "band":
            unique = list(dict.fromkeys(self.data["categories"]))
            count = len(unique)
            # d3.scaleBand().paddingInner(1).paddingOuter(0).align(0.5)
            step = (high - low) / max(1, count - 1)
            start = low + (high - low - step * (count - 1)) * 0.5
            if value not in unique:
                return low
            return start + step * unique.index(value)
        if value is None:
            return None
        number = float(value)
        d0, d1 = self.data["min"], self.data["max"]
        if self.position == "left":
            d0, d1 = d1, d0
        if d0 == d1:
            return (low + high) / 2
        return low + (number - d0) / (d1 - d0) * (high - low)

    def fit_across(self, width, height):
        """calculateSpaceIfDrawnHorizontally: the height an axis along the
        bottom or the top takes, each part shown if its config asks for it and it fits."""
        shows = self.config
        available = height
        if shows["showAxisLine"] and available > AXIS_LINE_WIDTH:
            available -= AXIS_LINE_WIDTH
            self.show_line = True
        if shows["showLabel"]:
            label_w, label_h = self.label_size()
            self.outer = min(label_w / 2, MAX_OUTER_PADDING * width)
            needed = label_h + LABEL_PAD * 2
            self.label_h = label_h
            if needed <= available:
                available -= needed
                self.show_label = True
        if shows["showTick"] and available >= TICK_LENGTH:
            self.show_tick = True
            available -= TICK_LENGTH
        if shows["showTitle"] and self.title:
            _w, self.title_h = self.measure(self.title, AXIS_TITLE_PX)
            needed = self.title_h + AXIS_TITLE_PAD * 2
            if needed <= available:
                available -= needed
                self.show_title = True
        self.box[2], self.box[3] = width, height - available
        return self.box[3]

    def fit_left(self, width, height):
        """calculateSpaceIfDrawnVertical: the width the axis takes."""
        shows = self.config
        available = width
        if shows["showAxisLine"] and available > AXIS_LINE_WIDTH:
            available -= AXIS_LINE_WIDTH
            self.show_line = True
        if shows["showLabel"]:
            label_w, label_h = self.label_size()
            self.outer = min(label_h / 2, MAX_OUTER_PADDING * height)
            needed = label_w + LABEL_PAD * 2
            if needed <= available:
                available -= needed
                self.show_label = True
        if shows["showTick"] and available >= TICK_LENGTH:
            self.show_tick = True
            available -= TICK_LENGTH
        if shows["showTitle"] and self.title:
            _w, self.title_h = self.measure(self.title, AXIS_TITLE_PX)
            needed = self.title_h + AXIS_TITLE_PAD * 2
            if needed <= available:
                available -= needed
                self.show_title = True
        self.box[2], self.box[3] = width - available, height
        return self.box[2]

    def make_room_for_bars(self):
        if BAR_WIDTH_TO_TICK_WIDTH * self.tick_distance() > self.outer * 2:
            self.outer = math.floor(BAR_WIDTH_TO_TICK_WIDTH * self.tick_distance() / 2)

    def shapes(self, text):
        x, y, w, h = self.box
        out = []
        ticks_at = [self.scale(value) for value in self.tick_values()]
        # The bottom axis reads outwards from the plot as line, ticks,
        # labels, title; the top one the same, upwards.
        line = AXIS_LINE_WIDTH if self.show_line else 0.0
        tick = TICK_LENGTH if self.show_tick else 0.0
        if self.position == "bottom":
            if self.show_line:
                out.append(sc.Line([(x, y + line / 2), (x + w, y + line / 2)],
                                   stroke=sc.FG, width=AXIS_LINE_WIDTH))
            if self.show_label:
                top = y + LABEL_PAD + tick + line
                out += [text(label, LABEL_PX, at, top, "center", "top")
                        for label, at in zip(self.tick_texts(), ticks_at)]
            if self.show_tick:
                out += [sc.Line([(at, y + line), (at, y + line + TICK_LENGTH)],
                                stroke=sc.FG, width=TICK_WIDTH) for at in ticks_at]
            if self.show_title:
                out.append(text(self.title, AXIS_TITLE_PX, (self.range[0] + self.range[1]) / 2,
                                y + h - AXIS_TITLE_PAD - self.title_h, "center", "top"))
        elif self.position == "top":
            bottom = y + h
            if self.show_line:
                out.append(sc.Line([(x, bottom - line / 2), (x + w, bottom - line / 2)],
                                   stroke=sc.FG, width=AXIS_LINE_WIDTH))
            if self.show_label:
                top = y + LABEL_PAD
                if self.show_title:
                    top += self.title_h + AXIS_TITLE_PAD * 2
                out += [text(label, LABEL_PX, at, top, "center", "top")
                        for label, at in zip(self.tick_texts(), ticks_at)]
            if self.show_tick:
                out += [sc.Line([(at, bottom - line), (at, bottom - line - TICK_LENGTH)],
                                stroke=sc.FG, width=TICK_WIDTH) for at in ticks_at]
            if self.show_title:
                out.append(text(self.title, AXIS_TITLE_PX, x + w / 2, y + AXIS_TITLE_PAD,
                                "center", "top"))
        else:
            right = x + w
            if self.show_line:
                out.append(sc.Line([(right - line / 2, y), (right - line / 2, y + h)],
                                   stroke=sc.FG, width=AXIS_LINE_WIDTH))
            if self.show_label:
                anchor = right - LABEL_PAD - tick - line
                out += [text(label, LABEL_PX, anchor, at, "right", "middle")
                        for label, at in zip(self.tick_texts(), ticks_at)]
            if self.show_tick:
                out += [sc.Line([(right - line, at), (right - line - TICK_LENGTH, at)],
                                stroke=sc.FG, width=TICK_WIDTH) for at in ticks_at]
            if self.show_title:
                out.append(text(self.title, AXIS_TITLE_PX, x + AXIS_TITLE_PAD, y + h / 2,
                                "left", "middle", vertical=True))
        return out


def _rgba(color):
    """A palette entry as cairo wants it, or the text colour if it isn't
    a colour at all."""
    rgba = Gdk.RGBA()
    if not color or not rgba.parse(color):
        return sc.FG
    return (rgba.red, rgba.green, rgba.blue, rgba.alpha)


def _plot_color(plot):
    """The author's colour, or the theme's pair of them."""
    if plot.dark_color is None:
        return _rgba(plot.color)
    return sc.PageColor(_rgba(plot.color), _rgba(plot.dark_color))


class _Layout:
    """Orchestrator.calculateVerticalSpace or calculateHorizontalSpace, then the drawable elements of
    each component in mermaid's order: title, plots, x axis, y axis."""

    def __init__(self, chart, measurer):
        self.chart = chart
        self.measurer = measurer

    def measure(self, text, px):
        return self.measurer.size(text, wrap=False, scale=px / textlib.FONT_PX)

    def text(self, string, px, x, y, horizontal, vertical_pos, *, vertical=False, color=sc.FG):
        """A Text anchored as mermaid anchors one: `horizontal` says which
        of its edges (or its middle) is at x, `vertical_pos` whether y is
        its top or its middle. `vertical` turns it to read upwards, its
        top edge at x."""
        w, h = self.measure(string, px)
        if vertical:
            return sc.Text(x, y - w / 2, h, w, string, scale=px / textlib.FONT_PX,
                           color=color, vertical=True)
        left = {"left": x, "center": x - w / 2, "right": x - w}[horizontal]
        top = y if vertical_pos == "top" else y - h / 2
        return sc.Text(left, top, w, h, string, scale=px / textlib.FONT_PX, color=color)

    def legend_entries(self):
        """The titled series, if the chart shows a legend."""
        if not self.chart.config.get("showLegend", True):
            return []
        return [plot for plot in self.chart.plots if plot.title]

    def legend_size(self, entries, width, height):
        """ChartLegend.calculateSpace: (width, height), or no room at all
        if it doesn't fit -- then mermaid draws no legend."""
        if not entries:
            return 0.0, 0.0
        text_w = max(self.measure(plot.title, LEGEND_PX)[0] for plot in entries)
        needed_w = LEGEND_PAD * 2 + LEGEND_MARKER + LEGEND_MARKER_GAP + text_w
        needed_h = LEGEND_PAD * 2 + len(entries) * LEGEND_PX + (len(entries) - 1) * LEGEND_ROW_GAP
        if needed_w > width or needed_h > height:
            return 0.0, 0.0
        return needed_w, needed_h

    def legend_shapes(self, entries, left, top):
        """One row per titled series, from (left, top) inside the padding:
        a square for a bar, a stroke for a line, then the title. Markers
        first and the titles after them, as mermaid groups them."""
        markers, titles = [], []
        for row, plot in enumerate(entries):
            y = top + row * (LEGEND_PX + LEGEND_ROW_GAP)
            color = _plot_color(plot)
            if plot.kind == "bar":
                markers.append(sc.Rect(left, y, LEGEND_MARKER, LEGEND_MARKER, fill=color))
            else:
                middle = y + LEGEND_MARKER / 2
                markers.append(sc.Line([(left, middle), (left + LEGEND_MARKER, middle)],
                                       stroke=color, width=LINE_WIDTH))
            titles.append(self.text(plot.title, LEGEND_PX, left + LEGEND_MARKER + LEGEND_MARKER_GAP,
                                    y + LEGEND_MARKER / 2, "left", "middle"))
        # Rects before paths, as mermaid's two marker groups come.
        markers.sort(key=lambda shape: not isinstance(shape, sc.Rect))
        return markers + titles

    def scene(self):
        chart = self.chart
        horizontal = chart.orientation == "horizontal"
        width, height = chart.width, chart.height
        chart_w = math.floor(width * chart.reserved / 100)
        chart_h = math.floor(height * chart.reserved / 100)
        available_w, available_h = width - chart_w, height - chart_h

        title_h = 0.0
        if chart.show_title and chart.title:
            title_w, text_h = self.measure(chart.title, TITLE_PX)
            title_h = text_h + 2 * TITLE_PAD
            title_box_w = max(title_w, width)
        plot_y = title_h
        available_h -= title_h

        # `side` is the axis down the left, `across` the one along the
        # bottom or the top. The x axis is fitted first in both charts.
        x_axis = _Axis(chart.x_axis, chart.x_config, "left" if horizontal else "bottom",
                       self.measure)
        y_axis = _Axis(chart.y_axis, chart.y_config, "top" if horizontal else "left",
                       self.measure)
        if horizontal:
            side, across = x_axis, y_axis
            plot_x = side.fit_left(available_w, available_h)
            available_w -= plot_x
            across_h = across.fit_across(available_w, available_h)
            plot_y += across_h
        else:
            side, across = y_axis, x_axis
            across_h = across.fit_across(available_w, available_h)
            plot_x = side.fit_left(available_w, available_h - across_h)
            available_w -= plot_x
        available_h -= across_h
        # The legend is sized against the plot's first, reserved height,
        # and then takes its width out of what the plot would have grown by.
        legend = self.legend_entries()
        legend_w, legend_h = self.legend_size(legend, available_w, chart_h)
        available_w -= legend_w
        chart_w += max(available_w, 0)
        chart_h += max(available_h, 0)

        across.range = (plot_x, plot_x + chart_w)
        across.box[:2] = plot_x, title_h if horizontal else plot_y + chart_h
        across.box[2] = chart_w
        side.range = (plot_y, plot_y + chart_h)
        side.box[:2] = 0.0, plot_y
        side.box[3] = chart_h
        if any(plot.kind == "bar" for plot in chart.plots):
            x_axis.make_room_for_bars()

        shapes = []
        if title_h:
            shapes.append(self.text(chart.title, TITLE_PX, title_box_w / 2, title_h / 2,
                                    "center", "middle"))
        bottom = plot_y + chart_h
        for plot in chart.plots:
            color = _plot_color(plot)
            points = [(x_axis.scale(x), y_axis.scale(y)) for x, y in plot.data]
            if plot.kind == "bar":
                bar_w = min(x_axis.outer * 2, x_axis.tick_distance()) * (1 - BAR_PADDING)
                for x, y in points:
                    # SVG draws no rect of negative height, and none at all
                    # for a missing value.
                    if y is None:
                        continue
                    if horizontal:
                        if y - plot_x >= 0:
                            shapes.append(sc.Rect(plot_x, x - bar_w / 2, y - plot_x, bar_w,
                                                  fill=color))
                    elif bottom - y >= 0:
                        shapes.append(sc.Rect(x - bar_w / 2, y, bar_w, bottom - y, fill=color))
                continue
            drawn = []
            for point in points:
                if point[1] is None:
                    break
                drawn.append(point[::-1] if horizontal else point)
            if len(drawn) > 1:
                shapes.append(sc.Line(drawn, stroke=color, width=LINE_WIDTH))
            for (x, y), label in zip(drawn, plot.point_labels or []):
                if not label:
                    continue
                if horizontal:
                    shapes.append(self.text(label, POINT_LABEL_PX, x + POINT_LABEL_OFFSET, y,
                                            "left", "middle", color=color))
                else:
                    shapes.append(self.text(label, POINT_LABEL_PX, x, y - POINT_LABEL_OFFSET,
                                            "center", "middle", color=color))
        if legend_w:
            shapes += self.legend_shapes(legend, plot_x + chart_w + LEGEND_PAD,
                                         plot_y + max((chart_h - legend_h) / 2, 0) + LEGEND_PAD)
        shapes += x_axis.shapes(self.text)
        shapes += y_axis.shapes(self.text)
        return sc.Scene(width, height, shapes, self.measurer.font_px).normalize()
