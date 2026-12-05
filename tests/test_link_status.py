"""The browser-style hover status: what the bottom-left bubble says for a
link, and the href resolution it shares with clicking.

The window is realised but never presented -- iter geometry isn't needed,
the hover handler is fed a resolved target directly through the same
methods the motion controller calls.
"""
import sys

import gi
import pytest
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gio, GLib, Graphene

Adw.init()

from lectern.window import LecternWindow


def make_window(tmp_path, text):
    doc = tmp_path / "doc.md"
    doc.write_text(text)
    return LecternWindow(None, Gio.File.new_for_path(str(doc)))


def test_absolute_url_is_shown_as_written(tmp_path):
    window = make_window(tmp_path, "[x](https://example.com/a?b=1)\n")
    window._show_link_status("https://example.com/a?b=1")
    assert window._link_status_revealer.get_reveal_child()
    assert window._link_status_label.get_text() == "https://example.com/a?b=1"


def test_relative_href_shows_the_file_it_resolves_to(tmp_path):
    window = make_window(tmp_path, "[x](sub/notes.txt#sec)\n")
    window._show_link_status("sub/notes.txt#sec")
    assert window._link_status_label.get_text() == f"file://{tmp_path}/sub/notes.txt"


def test_markdown_href_shows_the_section_a_click_lands_on(tmp_path):
    window = make_window(tmp_path, "[x](sub/other.md#caf%C3%A9)\n")
    window._show_link_status("sub/other.md#caf%C3%A9")
    assert window._link_status_label.get_text() == f"file://{tmp_path}/sub/other.md#café"


def test_percent_encoded_relative_href_resolves_to_the_decoded_file_name(tmp_path):
    # markdown-it hands out "my%20file.md" for `[x](<my file.md>)`; the
    # path must be decoded before it is treated as a filesystem path,
    # both for the status text and for what a click opens.
    window = make_window(tmp_path, "[x](<my file.md>)\n")
    assert window._resolve_href("my%20file.md") == f"file://{tmp_path}/my%20file.md"
    window._show_link_status("my%20file.md")
    assert window._link_status_label.get_text() == f"file://{tmp_path}/my file.md"


def test_href_with_an_escape_that_is_not_utf8_resolves_as_written(tmp_path):
    window = make_window(tmp_path, "[x](a%FF.md)\n")
    assert window._resolve_href("a%FF.md") == f"file://{tmp_path}/a%25FF.md"


def test_fragment_is_shown_as_written_and_not_resolved(tmp_path):
    window = make_window(tmp_path, "# Top\n\n[x](#top)\n")
    assert window._resolve_href("#top") is None
    window._show_link_status("#top")
    assert window._link_status_label.get_text() == "#top"


def test_empty_href_hides_the_status(tmp_path):
    window = make_window(tmp_path, "[x](https://example.com)\n")
    window._show_link_status("https://example.com")
    window._show_link_status("")
    assert not window._link_status_revealer.get_reveal_child()


def test_table_cell_links_get_a_hover_controller(tmp_path):
    window = make_window(tmp_path, "| a |\n|---|\n| [c](https://example.com) |\n")
    labels = window._renderer.table_link_labels
    assert len(labels) == 1
    kinds = [type(c) for c in labels[0].observe_controllers()]
    assert Gtk.EventControllerMotion in kinds


def test_textview_motion_over_a_table_link_leaves_the_status_alone(tmp_path):
    # The TextView's motion handler fires for the same event as the
    # table label's (motion bubbles up from the anchored child), and
    # used to hide the bubble the label had just shown.
    window = make_window(tmp_path, "| a |\n|---|\n| [c](https://example.com) |\n")
    window.present()
    while GLib.MainContext.default().pending():
        GLib.MainContext.default().iteration(False)

    label = window._renderer.table_link_labels[0]
    ok, point = label.compute_point(window._textview, Graphene.Point.zero())
    assert ok
    width, height = label.get_width(), label.get_height()
    assert width and height

    window._show_link_status("https://example.com")
    window._on_textview_motion(None, point.x + width / 2, point.y + height / 2)
    assert window._link_status_revealer.get_reveal_child()


def _controllers(widget, kind):
    model = widget.observe_controllers()
    return [model.get_item(i) for i in range(model.get_n_items())
            if isinstance(model.get_item(i), kind)]


def test_clicking_a_linked_image_opens_the_link(tmp_path, monkeypatch):
    window = make_window(tmp_path, "[![t](thumb.png)](<full size.png>)\n")
    opened = []
    monkeypatch.setattr(window, "_open_href", opened.append)
    image = window._images[0]
    _controllers(image, Gtk.GestureClick)[0].emit("released", 1, 0.0, 0.0)
    assert opened == ["full%20size.png"]


def test_hovering_a_linked_image_shows_where_it_goes(tmp_path):
    window = make_window(tmp_path, "[![t](thumb.png)](sub/full.png)\n")
    motion = _controllers(window._images[0], Gtk.EventControllerMotion)[0]
    motion.emit("enter", 0.0, 0.0)
    assert window._link_status_label.get_text() == f"file://{tmp_path}/sub/full.png"
    motion.emit("leave")
    assert not window._link_status_revealer.get_reveal_child()


def test_unlinked_image_gets_no_link_controllers(tmp_path):
    window = make_window(tmp_path, "![a](pic.png)\n")
    assert not _controllers(window._images[0], Gtk.GestureClick)


LINKED_DIAGRAM = '```mermaid\nflowchart LR\n  A --> B\n  click B href "sub/b.md"\n```\n'


def _linked_point(diagram):
    from lectern.mermaid.scene import Link
    [link] = [s for s in diagram.scene.shapes if isinstance(s, Link)]
    scale = diagram._scale
    return (link.x + link.w / 2) * scale, (link.y + link.h / 2) * scale


def test_clicking_a_linked_diagram_node_opens_the_link(tmp_path, monkeypatch):
    window = make_window(tmp_path, LINKED_DIAGRAM)
    opened = []
    monkeypatch.setattr(window, "_open_href", opened.append)
    diagram = window._diagrams[0]
    click = _controllers(diagram, Gtk.GestureClick)[0]
    click.emit("released", 1, 0.0, 0.0)         # the diagram's corner: no node
    assert opened == []
    click.emit("released", 1, *_linked_point(diagram))
    assert opened == ["sub/b.md"]


def test_hovering_a_linked_diagram_node_shows_where_it_goes(tmp_path):
    window = make_window(tmp_path, LINKED_DIAGRAM)
    diagram = window._diagrams[0]
    # Motion reaches every motion controller on the widget -- the
    # window's status one and the widget's own cursor one alike.
    def move(x, y):
        for motion in _controllers(diagram, Gtk.EventControllerMotion):
            motion.emit("motion", x, y)
    move(*_linked_point(diagram))
    assert window._link_status_label.get_text() == f"file://{tmp_path}/sub/b.md"
    move(0.0, 0.0)
    assert not window._link_status_revealer.get_reveal_child()


def test_unlinked_diagram_gets_no_link_controllers(tmp_path):
    window = make_window(tmp_path, "```mermaid\nflowchart LR\n  A --> B\n```\n")
    assert not _controllers(window._diagrams[0], Gtk.GestureClick)


def _follow(monkeypatch, tmp_path, href):
    """Click `href` in a document: what opened in Lectern, as
    (uri, fragment), and what went to the system's default handler."""
    window = make_window(tmp_path, f"[x]({href})\n")
    opened, launched = [], []
    monkeypatch.setattr(window, "get_application", lambda: object())
    monkeypatch.setattr(window, "_open_document", lambda f, frag: opened.append((f.get_uri(), frag)))
    monkeypatch.setattr(Gio.AppInfo, "launch_default_for_uri", lambda uri, ctx: launched.append(uri))
    window._open_href(href)
    return opened, launched


def test_markdown_link_opens_in_lectern_not_the_default_handler(monkeypatch, tmp_path):
    opened, launched = _follow(monkeypatch, tmp_path, "other.md")
    assert opened == [(f"file://{tmp_path}/other.md", "")]
    assert launched == []


def test_markdown_suffix_is_matched_case_insensitively(monkeypatch, tmp_path):
    opened, launched = _follow(monkeypatch, tmp_path, "sub/Other.MARKDOWN")
    assert opened == [(f"file://{tmp_path}/sub/Other.MARKDOWN", "")]
    assert launched == []


def test_markdown_link_with_fragment_opens_the_file_at_the_section(monkeypatch, tmp_path):
    opened, launched = _follow(monkeypatch, tmp_path, "other.md#sec")
    assert opened == [(f"file://{tmp_path}/other.md", "sec")]
    assert launched == []


def test_non_markdown_file_goes_to_the_default_handler(monkeypatch, tmp_path):
    opened, launched = _follow(monkeypatch, tmp_path, "notes.txt")
    assert opened == []
    assert launched == [f"file://{tmp_path}/notes.txt"]


def test_remote_markdown_goes_to_the_browser(monkeypatch, tmp_path):
    opened, launched = _follow(monkeypatch, tmp_path, "https://example.com/README.md")
    assert opened == []
    assert launched == ["https://example.com/README.md"]


@pytest.mark.skipif(
    sys.platform == "darwin",
    reason="macOS's Markdown UTI declares only .md and .markdown, not .mkd",
)
def test_markdown_extension_known_to_the_platform_opens_in_lectern(monkeypatch, tmp_path):
    # .mkd is registered for text/markdown by shared-mime-info; no list
    # of our own names it.
    opened, launched = _follow(monkeypatch, tmp_path, "notes.mkd")
    assert opened == [(f"file://{tmp_path}/notes.mkd", "")]
    assert launched == []


def test_absolute_file_uri_with_fragment_opens_the_file_at_the_section(monkeypatch, tmp_path):
    opened, launched = _follow(monkeypatch, tmp_path, f"file://{tmp_path}/other.md#sec")
    assert opened == [(f"file://{tmp_path}/other.md", "sec")]
    assert launched == []


def test_percent_encoded_fragment_finds_its_heading(tmp_path):
    # markdown-it hands out "#caf%C3%A9" for `[x](#café)`; the heading's
    # slug is "café" as written.
    window = make_window(tmp_path, "# Café\n\n[x](#café)\n")
    scrolled = []
    window._scroll_to_mark_name = scrolled.append
    window._scroll_to_heading("caf%C3%A9")
    assert scrolled == [window._renderer.heading_mark_name("café")]
    assert scrolled[0] is not None


def test_fragment_that_does_not_decode_to_utf8_is_looked_up_as_written(tmp_path):
    # GLib raises, rather than returning None, for an escape decoding to
    # bytes that aren't UTF-8; markdown-it passes an author's %FF through.
    window = make_window(tmp_path, "# Top\n\n[x](#caf%FF)\n")
    scrolled = []
    window._scroll_to_mark_name = scrolled.append
    window._scroll_to_heading("caf%FF")
    assert scrolled == [None]
    assert window._describe_href("#caf%FF") == "#caf%FF"


def test_percent_encoded_fragment_is_shown_decoded(tmp_path):
    window = make_window(tmp_path, "# Café\n\n[x](#café)\n")
    assert window._describe_href("#caf%C3%A9") == "#café"


def test_link_to_this_document_scrolls_here_instead_of_opening_it_again(monkeypatch, tmp_path):
    window = make_window(tmp_path, "# Top\n\n## Install\n\n[x](doc.md#install)\n")
    scrolled = []
    monkeypatch.setattr(window, "_scroll_to_mark_name", scrolled.append)
    opened, launched = [], []
    monkeypatch.setattr(window, "get_application", lambda: object())
    monkeypatch.setattr(window, "_open_document", lambda f, frag: opened.append(f))
    monkeypatch.setattr(Gio.AppInfo, "launch_default_for_uri", lambda uri, ctx: launched.append(uri))
    window._open_href("doc.md#install")
    window._open_href("./doc.md")
    assert scrolled == [window._renderer.heading_mark_name("install")]
    assert opened == [] and launched == []


def test_linked_document_opens_scrolled_to_its_section(tmp_path):
    # The real thing, presented: a scroll asked for before the new view
    # is mapped is dropped without a trace, so only a shown window and a
    # running main loop can tell whether it landed.
    filler = "\n\n".join(f"Paragraph {i} " + "words " * 40 for i in range(60))
    (tmp_path / "other.md").write_text(f"# Top\n\n{filler}\n\n## Target\n\nhere\n\n{filler}\n")
    window = make_window(tmp_path, "[x](other.md#target)\n")
    opened = window._open_document(Gio.File.new_for_path(str(tmp_path / "other.md")), "target")
    try:
        view = opened._textview
        adjustment = opened._scrolled.get_vadjustment()

        def heading_line():
            # Looked up afresh each time: the file watcher can still
            # report the write above and reload, which swaps the buffer.
            buffer = view.get_buffer()
            mark = buffer.get_mark(opened._renderer.heading_mark_name("target"))
            return view.get_line_yrange(buffer.get_iter_at_mark(mark))

        context = GLib.MainContext.default()
        # Until the (animated) scroll has come to rest: moved, then
        # unchanged for a quarter of a second.
        deadline = GLib.get_monotonic_time() + 5_000_000
        last, still_since = None, None
        while GLib.get_monotonic_time() < deadline:
            context.iteration(context.pending())
            value, now = adjustment.get_value(), GLib.get_monotonic_time()
            if value != last:
                last, still_since = value, now
            elif value > 0 and now - still_since > 250_000 and heading_line().height > 0:
                break
            if not context.pending():
                GLib.usleep(5_000)
        heading_y = heading_line().y
        assert adjustment.get_value() > 0
        assert adjustment.get_value() <= heading_y < adjustment.get_value() + adjustment.get_page_size()
    finally:
        opened.destroy()
