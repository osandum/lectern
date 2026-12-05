"""The recently-opened list, backed by Gtk.RecentManager -- the
desktop-wide recent-files store the file manager and Gtk.FileDialog also
use. No GSettings schema, no private file, and it works under the Flatpak
document portal where a path-based store would not (see the
sticky_settings module docstring for why paths are unreliable there).

All Gtk.RecentManager use is funnelled through here so the rest of the app
has a small call surface, and so tests can pass their own manager
(Gtk.RecentManager(filename=...)) rather than touching the real store.
"""
import functools

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gio, GLib

_MIME_TYPES = ("text/markdown", "text/x-markdown")
MAX_ITEMS = 10


def _default():
    return Gtk.RecentManager.get_default()


def record(uri, *, manager=None):
    """Note a document as just opened. Safe to call on every open -- the
    manager just bumps the timestamp on a URI it already holds.

    add_full rather than add_item: add_item derives the registering
    application from g_get_application_name(), which is only set once a
    GApplication is running -- so it silently no-ops (with a warning) when
    called from a plain script or a test. Naming Lectern explicitly also
    puts a usable app_exec in the shared store for other consumers."""
    data = Gtk.RecentData()
    data.app_name = "Lectern"
    data.app_exec = "lectern %u"
    data.mime_type = "text/markdown"
    data.is_private = False
    (manager or _default()).add_full(uri, data)


def markdown_items(limit=MAX_ITEMS, *, manager=None):
    """The still-existing Markdown entries, most-recently-opened first,
    capped at `limit`."""
    infos = [
        info for info in (manager or _default()).get_items()
        if info.exists() and _is_markdown(info)
    ]
    infos.sort(key=_recency, reverse=True)
    return infos[:limit]


def clear(*, manager=None):
    (manager or _default()).purge_items()


def is_markdown_uri(uri):
    """Whether a URI names a Markdown file, as the platform's own type
    database guesses it from the name -- shared-mime-info on Linux, UTIs
    on macOS -- so it takes every extension registered for Markdown, not
    a list of our own. The name only, no I/O: it also answers for a file
    that doesn't exist, and sniffing the content couldn't do better,
    since Markdown is plain text with no signature to find.

    The guess's "uncertain" flag is ignored: it is set for .md, which is
    also a Mega Drive ROM's extension."""
    if not uri:
        return False
    name = Gio.File.new_for_uri(uri).get_basename()
    if not name:
        return False
    content_type, _uncertain = Gio.content_type_guess(name, None)
    return Gio.content_type_is_a(content_type, _markdown_type())


@functools.cache
def _markdown_type():
    # Cached: the recent-files filter asks once per item in a
    # desktop-wide store that can hold a thousand.
    return Gio.content_type_from_mime_type("text/markdown")


def _is_markdown(info):
    if (info.get_mime_type() or "") in _MIME_TYPES:
        return True
    return is_markdown_uri(info.get_uri())


def _recency(info):
    # get_modified(), not get_visited(): re-registering an already-known
    # URI (opening a file a second time) bumps only "modified" -- "visited"
    # stays frozen at first registration -- so sorting on "visited" would
    # leave a just-reopened document stuck wherever it already sat.
    modified = info.get_modified()
    # GTK4 returns a GLib.DateTime; older bindings handed back a Unix int.
    return modified.to_unix() if isinstance(modified, GLib.DateTime) else modified
