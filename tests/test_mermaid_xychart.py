"""xycharts: what mermaid's xychart parser makes of a source, and how
Lectern draws it.

What a source *means* is held to mermaid's own reading by the
conformance corpus (mermaid_corpus/, family `xychart`); these pin down
the parts of that reading worth stating outright, what Lectern refuses
to draw, and the drawing. As in test_mermaid.py, geometry is asserted as
relations, not coordinates.
"""
import cairo
import pytest

from lectern import mermaid
from lectern.mermaid import draw as drawlib, scene as sc, text as textlib, xychart
from lectern.mermaid.common import Invalid, Unsupported, front_matter
from lectern.tags import diagram_palette

from test_mermaid import build, render, texts

# The shape of the user documents this was written for: categories of
# two unquoted words, a titled y axis with a range, a palette given in
# front matter.
FIXTURE = """---
config:
  themeVariables:
    xyChart:
      plotColorPalette: "#d9534f, #2b7bba"
---
xychart-beta
    title "open issues"
    x-axis [Jun 14, Jun 28, Jul 12, Jul 26]
    y-axis "Issues" 0 --> 900
    line [451, 462, 337, 799]
    line [29, 23, 27, 82]
"""

BARS = """xychart-beta
    x-axis [a, b, c]
    y-axis 0 --> 30
    bar [10, 30, 20]
    line [5, 15, 25]
"""


def lines(scene):
    return [shape for shape in scene.shapes if isinstance(shape, sc.Line)]


def series(scene):
    """The series lines, told from axis lines and ticks by their colour."""
    return [line for line in lines(scene) if isinstance(line.stroke, tuple)]


def bars(scene):
    return [shape for shape in scene.shapes if isinstance(shape, sc.Rect)]


def text(scene, string):
    [found] = [shape for shape in scene.shapes if isinstance(shape, sc.Text)
               and shape.text == string]
    return found


def middle_y(shape):
    return shape.y + shape.h / 2


# -- reading ---------------------------------------------------------------

def test_both_headers_are_xycharts():
    for header in ("xychart-beta", "xychart"):
        assert isinstance(mermaid.parse(f"{header}\n  line [1, 2]\n"), xychart.XYChart)


def test_unquoted_words_are_joined_without_their_spaces_as_mermaid_does():
    chart = mermaid.parse(FIXTURE)
    assert chart.x_axis["categories"] == ["Jun14", "Jun28", "Jul12", "Jul26"]
    # Quoted, the space stays.
    chart = mermaid.parse('xychart-beta\n  x-axis ["Jun 14", Jun 28]\n  line [1, 2]\n')
    assert chart.x_axis["categories"] == ["Jun 14", "Jun28"]


def test_reads_the_title_axes_and_series():
    chart = mermaid.parse(FIXTURE)
    assert chart.title == "open issues"
    assert chart.y_axis == {"type": "linear", "title": "Issues", "min": 0, "max": 900}
    assert [plot.kind for plot in chart.plots] == ["line", "line"]
    assert chart.plots[0].data == [["Jun14", 451], ["Jun28", 462], ["Jul12", 337],
                                   ["Jul26", 799]]


def test_the_palette_comes_from_front_matter_or_a_directive_else_the_theme():
    assert [p.color for p in mermaid.parse(FIXTURE).plots] == ["#d9534f", "#2b7bba"]
    directive = ('%%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#f00, #0f0"}}}}%%\n'
                 "xychart-beta\n  line [1, 2]\n  line [2, 1]\n  bar [1, 1]\n")
    # A palette runs out into its start again.
    assert [p.color for p in mermaid.parse(directive).plots] == ["#f00", "#0f0", "#f00"]
    default = mermaid.parse("xychart-beta\n  line [1, 2]\n  bar [2, 1]\n")
    assert [p.color for p in default.plots] == ["#ECECFF", "#8493A6"]
    themed = mermaid.parse('%%{init: {"theme": "dark"}}%%\nxychart-beta\n  line [1, 2]\n')
    assert themed.plots[0].color == "#3498db"


def painted_bar(source, dark):
    """The colour the first bar comes out in on a light or dark page."""
    scene = build(source)
    bar = bars(scene)[0]
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(scene.width) + 1, int(scene.height) + 1)
    drawlib.draw_scene(cairo.Context(surface), scene, diagram_palette(dark), mermaid.ui_font())
    surface.flush()
    at = int(bar.y + bar.h / 2) * surface.get_stride() + int(bar.x + bar.w / 2) * 4
    blue, green, red = surface.get_data()[at:at + 3]
    return f"#{red:02x}{green:02x}{blue:02x}"


def test_theme_colours_follow_the_page_as_on_github():
    chart = "xychart-beta\n  bar [2, 1]\n"
    assert painted_bar(chart, dark=False) == "#ececff"
    assert painted_bar(chart, dark=True) == "#3498db"
    themed = '%%{init: {"theme": "dark"}}%%\n' + chart
    assert painted_bar(themed, dark=True) == "#3498db"
    # A palette the author spelled out is adapted, not swapped.
    own = '%%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#ECECFF"}}}}%%\n' + chart
    assert painted_bar(own, dark=False) == "#ececff"
    assert painted_bar(own, dark=True) not in ("#ececff", "#3498db")


def test_without_axes_x_counts_the_points_and_y_spans_the_data():
    chart = mermaid.parse("xychart-beta\n  line [3, -2, 7.5]\n")
    assert chart.x_axis == {"type": "linear", "title": "", "min": 1, "max": 3}
    assert (chart.y_axis["min"], chart.y_axis["max"]) == (-2, 7.5)
    assert [x for x, _y in chart.plots[0].data] == ["1", "2", "3"]


def test_a_numeric_x_axis_spreads_a_series_over_it():
    chart = mermaid.parse("xychart-beta\n  x-axis 0 --> 10\n  line [1, 4, 2, 8, 5]\n")
    assert [x for x, _y in chart.plots[0].data] == ["0", "2.5", "5", "7.5", "10"]


def test_a_series_is_cut_to_the_categories_and_a_short_one_left_open():
    chart = mermaid.parse("xychart-beta\n  x-axis [a, b, c]\n  bar [1, 2, 3, 4]\n  line [1]\n")
    assert chart.plots[0].data == [["a", 1], ["b", 2], ["c", 3]]
    assert chart.plots[1].data == [["a", 1], ["b", None], ["c", None]]


def test_numbers_are_spelled_as_javascript_spells_them():
    spelled = {1.0: "1", 2.5: "2.5", -0.5: "-0.5", 1e-7: "1e-7", 1e21: "1e+21",
               123456789012.0: "123456789012", 0.1 + 0.2: "0.30000000000000004"}
    assert {value: xychart._js_number(value) for value in spelled} == spelled


def test_ticks_are_d3s():
    assert xychart.ticks(0, 900) == [0, 100, 200, 300, 400, 500, 600, 700, 800, 900]
    assert xychart.ticks(-2, 7.5) == list(range(-2, 8))
    assert xychart.ticks(0, 1) == [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1]
    assert xychart.ticks(4000, 11000) == list(range(4000, 11001, 500))
    assert xychart.ticks(-1e6, 3e7) == list(range(0, 30000001, 2000000))


def test_front_matter_beyond_plain_mappings_is_refused_not_guessed_at():
    assert front_matter("---\nconfig:\n  theme: dark # comment\n  'q': \"x: y\"\n---\nx\n") == \
        {"config": {"theme": "dark", "q": "x: y"}}
    with pytest.raises(Unsupported):
        mermaid.parse("---\nconfig:\n  xyChart: {chartOrientation: horizontal}\n---\n"
                      "xychart-beta\n  bar [1, 2]\n")


def test_front_matter_is_still_a_fallback_for_the_other_families():
    # Only xycharts read it so far; the rest would lose what it says.
    with pytest.raises(Unsupported):
        mermaid.parse("---\ntitle: T\n---\nflowchart LR\n  A --> B\n")


# -- refusing --------------------------------------------------------------

@pytest.mark.parametrize("source", [
    '%%{init: {"xyChart": {"xAxis": {"labelRotation": 45}}}}%%\nxychart-beta\n  bar [1, 2]\n',
    "---\nconfig:\n  xyChart:\n    showDataLabel: true\n---\nxychart-beta\n  bar [1, 2]\n",
    # Text mermaid would show escaped.
    'xychart-beta\n  x-axis ["a < b", c]\n  bar [1, 2]\n',
])
def test_what_lectern_doesnt_draw_is_refused(source):
    with pytest.raises(Unsupported):
        mermaid.parse(source)


def test_uppercase_horizontal_stays_vertical_as_in_mermaid():
    assert mermaid.parse("xychart-beta HORIZONTAL\n  bar [1, 2]\n").orientation == "vertical"


@pytest.mark.parametrize("source", [
    "xychart-beta\n  title A bar chart\n  bar [1, 2]\n",       # `bar` is a keyword
    "xychart-beta\n  x-axis [a, b]; title Q3 2024\n  line [1, 2]\n",   # lexed in the axis state
    "xychart-beta\n  line [1, , 2]\n",
    "xychart-beta\n  x-axis [a, b]\n",                           # nothing to plot
])
def test_what_mermaid_refuses_is_refused_as_mermaids(source):
    with pytest.raises(Invalid):
        mermaid.parse(source)


# -- drawing ---------------------------------------------------------------

LEGEND = """xychart-beta
    title "Latency"
    x-axis [90d, 60d, 30d]
    y-axis "Seconds" 0 --> 120
    bar "p95" [112, 75, 90]
    line "average" [48, 41, 52]
    line [10, 20, 30]
"""

def test_a_line_runs_left_to_right_through_its_categories_evenly():
    scene = build(FIXTURE)
    first = series(scene)[0]
    xs = [x for x, _y in first.points]
    gaps = [b - a for a, b in zip(xs, xs[1:])]
    assert all(gap > 0 for gap in gaps)
    assert max(gaps) - min(gaps) < 1e-6
    # Each point sits over its category's label.
    for (x, _y), label in zip(first.points, ["Jun14", "Jun28", "Jul12", "Jul26"]):
        shape = text(scene, label)
        assert shape.x + shape.w / 2 == pytest.approx(x)


def test_the_y_range_is_the_one_given():
    scene = build(FIXTURE)
    bottom, top = middle_y(text(scene, "0")), middle_y(text(scene, "900"))
    assert top < bottom
    assert [t for t in texts(scene) if t.isdigit()] == [str(n) for n in range(0, 901, 100)]
    for (_x, y), value in zip(series(scene)[0].points, [451, 462, 337, 799]):
        assert y == pytest.approx(bottom + (top - bottom) * value / 900)


def test_series_are_drawn_in_their_colours_and_order():
    scene = build(FIXTURE)
    red, blue = series(scene)
    assert red.stroke[:3] == pytest.approx((0xd9 / 255, 0x53 / 255, 0x4f / 255))
    assert blue.stroke[:3] == pytest.approx((0x2b / 255, 0x7b / 255, 0xba / 255))
    assert scene.shapes.index(red) < scene.shapes.index(blue)


def test_bars_stand_on_the_axis_centred_on_their_categories():
    scene = build(BARS)
    found = bars(scene)
    assert len(found) == 3
    base = {round(bar.y + bar.h, 6) for bar in found}
    assert len(base) == 1
    for bar, label in zip(found, ["a", "b", "c"]):
        shape = text(scene, label)
        assert bar.x + bar.w / 2 == pytest.approx(shape.x + shape.w / 2)
    # Up to their values on the y axis. Not from its 0: as in mermaid,
    # a bar stands on the axis line, a little below where 0 is.
    for bar, value in zip(found, ["10", "30", "20"]):
        assert bar.y == pytest.approx(middle_y(text(scene, value)))
    assert found[0].y + found[0].h > middle_y(text(scene, "0"))
    # In series order, so the line comes after the bars it crosses.
    assert scene.shapes.index(found[-1]) < scene.shapes.index(series(scene)[0])


def test_the_title_is_on_top_and_the_y_title_reads_upwards_left_of_the_labels():
    scene = build(FIXTURE)
    title, y_title = text(scene, "open issues"), text(scene, "Issues")
    assert title.y + title.h <= min(middle_y(text(scene, "900")), series(scene)[0].points[-1][1])
    assert y_title.vertical and y_title.h > y_title.w
    assert y_title.x + y_title.w < text(scene, "900").x


HORIZONTAL = """xychart-beta horizontal
    title "T"
    x-axis "Kind" [a, b, c]
    y-axis "Count" 0 --> 30
    bar [10, 30, 20]
    line [5 "low", 15, 25]
"""


def test_a_horizontal_chart_has_its_values_along_the_top():
    scene = build(HORIZONTAL)
    title, count, kind = text(scene, "T"), text(scene, "Count"), text(scene, "Kind")
    zero, thirty = text(scene, "0"), text(scene, "30")
    # Down from the title: the y axis's title, its labels, then the plot.
    assert title.y + title.h <= count.y and count.y + count.h <= zero.y
    assert zero.y == thirty.y and zero.x < thirty.x
    assert zero.y + zero.h < min(bar.y for bar in bars(scene))
    assert kind.vertical and kind.x + kind.w < text(scene, "a").x
    # Categories from the top.
    assert middle_y(text(scene, "a")) < middle_y(text(scene, "b")) < middle_y(text(scene, "c"))


def test_horizontal_bars_grow_rightwards_from_the_axis():
    scene = build(HORIZONTAL)
    found = bars(scene)
    assert len({round(bar.x, 6) for bar in found}) == 1
    for bar, category, value in zip(found, ["a", "b", "c"], ["10", "30", "20"]):
        assert bar.y + bar.h / 2 == pytest.approx(middle_y(text(scene, category)))
        label = text(scene, value)
        assert bar.x + bar.w == pytest.approx(label.x + label.w / 2)
    [line] = series(scene)
    for (x, y), category in zip(line.points, ["a", "b", "c"]):
        assert y == pytest.approx(middle_y(text(scene, category)))
    # A point's label goes beside it, not over it.
    low = text(scene, "low")
    assert low.x > line.points[0][0]
    assert middle_y(low) == pytest.approx(line.points[0][1])


def test_a_horizontal_numeric_x_axis_runs_upwards_as_in_mermaid():
    scene = build("xychart-beta horizontal\n  x-axis 1 --> 3\n  line [1, 2, 3]\n")
    ys = [y for _x, y in series(scene)[0].points]
    assert ys == sorted(ys, reverse=True)


def test_orientation_can_come_from_the_config_and_ignores_label_rotation():
    chart = mermaid.parse('%%{init: {"xyChart": {"chartOrientation": "horizontal", '
                          '"xAxis": {"labelRotation": 45}}}}%%\nxychart-beta\n  bar [1, 2]\n')
    assert chart.orientation == "horizontal"


def test_a_horizontal_legend_stays_right_of_the_plot():
    scene = build(HORIZONTAL.replace("bar [", 'bar "Seen" ['))
    plot_bars = [bar for bar in bars(scene) if bar.w > xychart.LEGEND_MARKER]
    assert text(scene, "Seen").x > max(bar.x + bar.w for bar in plot_bars)


def test_a_turned_label_is_drawn_inside_its_box():
    length, height = textlib.Measurer(mermaid.ui_font()).size("Issues per week", wrap=False)
    scene = sc.Scene(60, 200, [], textlib.FONT_PX)
    label = scene.add(sc.Text(20, 40, height, length, "Issues per week", vertical=True))
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 60, 200)
    drawlib.draw_scene(cairo.Context(surface), scene, diagram_palette(False), mermaid.ui_font())
    surface.flush()
    stride, data = surface.get_stride(), surface.get_data()
    inked = [(x, y) for y in range(200) for x in range(60) if data[y * stride + x * 4 + 3]]
    xs, ys = [x for x, _y in inked], [y for _x, y in inked]
    assert label.x - 1 <= min(xs) and max(xs) <= label.x + label.w + 1
    assert label.y - 1 <= min(ys) and max(ys) <= label.y + label.h + 1
    assert max(ys) - min(ys) > 2 * (max(xs) - min(xs))


def test_an_xychart_fence_is_drawn_not_listed():
    renderer, _buffer = render(f"```mermaid\n{FIXTURE}```\n")
    assert len(renderer.diagrams) == 1
    assert [item.kind for item in renderer.print_model] == ["diagram"]
    assert isinstance(renderer.print_model[0].diagram, xychart.XYChart)


def test_paper_lays_the_chart_out_again_in_the_print_font(tmp_path):
    from gi.repository import Gtk
    from lectern import printing
    renderer, _buffer = render(f"```mermaid\n{FIXTURE}```\n")
    [item] = renderer.print_model
    block = printing._diagram_block(item, 0, 500, 700, printing._base_font(),
                                    diagram_palette(False))
    assert block is not None
    out = tmp_path / "chart.pdf"
    result = printing.PrintCoordinator().print_document(
        None, renderer.print_model, False, "Chart", "chart.md",
        action=Gtk.PrintOperationAction.EXPORT, export_path=str(out))
    assert result == Gtk.PrintOperationResult.APPLY
    assert out.stat().st_size > 0


def test_titled_series_get_a_legend_right_of_the_plot():
    scene = build(LEGEND)
    p95, average = text(scene, "p95"), text(scene, "average")
    # In series order, the untitled one left out.
    assert p95.y < average.y
    assert [t for t in texts(scene) if t in ("p95", "average")] == ["p95", "average"]
    plot_right = text(scene, "30d").x + text(scene, "30d").w / 2
    assert p95.x > plot_right and average.x == pytest.approx(p95.x)
    # A square for the bar, a short stroke for the line, each left of its
    # title and level with it.
    square = [r for r in bars(scene) if r.w == r.h == pytest.approx(xychart.LEGEND_MARKER)]
    assert len(square) == 1 and square[0].x + square[0].w < p95.x
    assert middle_y(square[0]) == pytest.approx(middle_y(p95))
    [stroke] = [line for line in series(scene) if len(line.points) == 2]
    assert stroke.points[1][0] < average.x
    assert stroke.points[0][1] == pytest.approx(middle_y(average))
    assert stroke.stroke == series(scene)[0].stroke


def test_the_legend_is_centred_on_the_plot_and_narrows_it():
    with_legend = build(LEGEND)
    without = build(LEGEND.replace('"p95" ', "").replace('"average" ', ""))
    right = lambda scene: text(scene, "30d").x + text(scene, "30d").w / 2
    assert right(with_legend) < right(without)
    top, bottom = middle_y(text(with_legend, "120")), middle_y(text(with_legend, "0"))
    rows = (middle_y(text(with_legend, "p95")) + middle_y(text(with_legend, "average"))) / 2
    assert abs(rows - (top + bottom) / 2) < xychart.LEGEND_PX


def test_show_legend_false_hides_it():
    scene = build("---\nconfig:\n  xyChart:\n    showLegend: false\n---\n" + LEGEND)
    assert "p95" not in texts(scene) and "average" not in texts(scene)


# -- review follow-ups -----------------------------------------------------

def test_y_axis_is_a_keyword_in_the_state_a_semicolon_leaves():
    chart = mermaid.parse("xychart-beta\n  x-axis [a, b]; y-axis 0 --> 10\n  line [1, 2]\n")
    assert (chart.y_axis["min"], chart.y_axis["max"]) == (0, 10)


@pytest.mark.parametrize("source", [
    "xychart-beta\n  x-axis [\u017fa, b]\n  line [1, 2]\n",     # long s: not ASCII [A-Za-z]
    "xychart-beta\n  line [1, \u0663]\n",                        # an Arabic-Indic 3: not [0-9]
])
def test_letters_and_digits_are_ascii_as_in_javascript(source):
    with pytest.raises(Invalid):
        mermaid.parse(source)


@pytest.mark.parametrize("setting", [
    "width: 0", "width: -5", "height: 9e9", "height: 10001", "width: .inf",
    "plotReservedSpacePercent: 101", "plotReservedSpacePercent: -1", 'width: "700"',
])
def test_a_canvas_out_of_range_is_refused(setting):
    with pytest.raises(Unsupported):
        mermaid.parse(f"---\nconfig:\n  xyChart:\n    {setting}\n---\nxychart-beta\n  line [1, 2]\n")


def test_a_canvas_in_range_is_honoured():
    chart = mermaid.parse("---\nconfig:\n  xyChart:\n    width: 10000\n    height: 300\n"
                          "    plotReservedSpacePercent: 0\n---\nxychart-beta\n  line [1, 2]\n")
    assert (chart.width, chart.height, chart.reserved) == (10000, 300, 0)


def test_a_huge_scene_neither_sizes_a_huge_widget_nor_breaks_copying():
    from lectern import clipboard
    from lectern.mermaid.view import MAX_WIDGET_PX, DiagramView
    for size in (9e9, float("inf")):
        scene = sc.Scene(size, size, [], textlib.FONT_PX)
        view = DiagramView(scene, mermaid.ui_font())
        assert view.get_content_width() == view.get_content_height() == MAX_WIDGET_PX
        assert clipboard._diagram_data_uri(view) is None


@pytest.mark.parametrize("matter", [
    "config: 5",
    "title: 5",
    "title: true",
])
def test_front_matter_of_the_wrong_kind_is_refused(matter):
    with pytest.raises(Unsupported):
        mermaid.parse(f"---\n{matter}\n---\nxychart-beta\n  line [1, 2]\n")


def test_a_front_matter_title_is_a_title_and_an_empty_one_none():
    assert mermaid.parse("---\ntitle: Sales\n---\nxychart-beta\n  line [1, 2]\n").title == "Sales"
    assert mermaid.parse('---\ntitle: ""\nconfig:\n---\nxychart-beta\n  line [1, 2]\n').title == ""
    # A title statement still wins, as it is parsed after.
    assert mermaid.parse("---\ntitle: Sales\n---\nxychart-beta\n  title Q1\n  line [1, 2]\n"
                         ).title == "Q1"


def test_front_matter_reads_only_what_js_yaml_reads_the_same_way():
    assert front_matter('---\na: "x\\u0041\\n\\/"\nb: -1.5e3\nc: hello world\nd: null\n---\n') == \
        {"a": "xA\n/", "b": -1500.0, "c": "hello world", "d": None}


@pytest.mark.parametrize("value", [
    # Escapes YAML reads and JSON doesn't, or reads differently.
    r'"\x41"', r'"\e"', r'"\ud800"', r'"\N"',
    # The other spellings js-yaml's JSON schema gives a null, a boolean
    # or a number.
    "True", "FALSE", "~", "Null", "0x1F", "0o17", "+1", "01", ".5", "1.", ".inf", "-.Inf",
    ".nan", "1_000", "1e400",
    # A mapping in disguise.
    "b: c", "b:",
])
def test_front_matter_refuses_what_js_yaml_could_read_otherwise(value):
    with pytest.raises(Unsupported):
        front_matter(f"---\na: {value}\n---\n")


@pytest.mark.parametrize("matter", ["a: 1\na: 2", '"a\\"b": 1', "a:\n  b: 1\n  b: 2"])
def test_front_matter_refuses_duplicate_and_escaped_keys(matter):
    with pytest.raises(Unsupported):
        front_matter(f"---\n{matter}\n---\n")


def test_front_matter_reading_is_linear_in_a_long_line():
    import time
    started = time.monotonic()
    for line in ("a:" + " " * 40000 + "b", "a" + " " * 40000 + "x", "a" + " " * 40000 + ":",
                 "a: " + "b " * 20000 + "#", " " * 40000 + "#"):
        try:
            front_matter(f"---\n{line}\n---\n")
        except Unsupported:
            pass
    assert time.monotonic() - started < 1.0


def test_the_neo_and_redux_themes_take_base_colours():
    for theme in ("neo", "neo-dark", "redux", "redux-dark", "redux-color", "redux-dark-color"):
        chart = mermaid.parse(f'%%{{init: {{"theme": "{theme}"}}}}%%\nxychart-beta\n  bar [1]\n')
        assert chart.plots[0].color == "#FFF4DD"


def _with_axes(x_axis="", y_axis=""):
    return ("---\nconfig:\n  xyChart:\n"
            + (f"    xAxis:\n      {x_axis}\n" if x_axis else "")
            + (f"    yAxis:\n      {y_axis}\n" if y_axis else "")
            + "---\n" + FIXTURE.split("---\n", 2)[2])


def test_axis_parts_can_be_switched_off():
    full = build(FIXTURE)
    assert "Jun14" not in texts(build(_with_axes(x_axis="showLabel: false")))
    assert "900" not in texts(build(_with_axes(y_axis="showLabel: false")))
    assert "Issues" not in texts(build(_with_axes(y_axis="showTitle: false")))
    # Ticks and axis lines are the black (role-coloured) lines.
    axis_lines = lambda scene: [line for line in lines(scene) if line not in series(scene)]
    no_ticks = build(_with_axes(x_axis="showTick: false"))
    assert len(axis_lines(no_ticks)) == len(axis_lines(full)) - 4
    no_line = build(_with_axes(y_axis="showAxisLine: false"))
    assert len(axis_lines(no_line)) == len(axis_lines(full)) - 1
    # The room they took goes to the plot: without its labels, the x axis
    # takes less height, so the plot reaches further down.
    lowest = lambda scene: max(y for line in series(scene) for _x, y in line.points)
    assert lowest(build(_with_axes(x_axis="showLabel: false"))) > lowest(full)


def test_turned_x_labels_are_refused_and_an_angle_mermaid_ignores_is_not():
    with pytest.raises(Unsupported):
        mermaid.parse(_with_axes(x_axis="labelRotation: 45"))
    assert mermaid.parse(_with_axes(x_axis="labelRotation: 120"))
    assert mermaid.parse(_with_axes(y_axis="labelRotation: 45"))
