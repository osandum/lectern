"""FileWatcher (lectern/filewatch.py). The debounce is exercised by feeding
monitor events straight to its handler rather than through a live watch:
which events a save produces, and when, differs per GIO backend, and the
sequences below are the ones inotify (Linux) and kqueue (macOS) were seen
to produce.
"""
import time

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib

import pytest

from lectern import filewatch
from lectern.filewatch import FileWatcher


def test_monitor_failure_leaves_a_watcher_that_can_still_be_closed(tmp_path, monkeypatch):
    """gfile.monitor_file() can raise (an inotify watch limit, a
    filesystem that doesn't support monitoring) -- that shouldn't be
    fatal to opening a document, just to its live-reload support."""
    path = tmp_path / "doc.md"
    path.write_text("hello\n", encoding="utf-8")
    gfile = Gio.File.new_for_path(str(path))

    def raise_error(*_args, **_kwargs):
        raise GLib.Error("simulated monitor failure")

    monkeypatch.setattr(Gio.File, "monitor_file", raise_error)
    watcher = FileWatcher(gfile)
    assert watcher._monitor is None
    watcher.close()  # must not raise on a watcher that never got a monitor


def test_successful_monitor_creation_is_unaffected():
    path_gfile = Gio.File.new_for_path("/tmp")
    watcher = FileWatcher(path_gfile)
    assert watcher._monitor is not None
    watcher.close()


E = Gio.FileMonitorEvent


def _spin(ms):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        ctx.iteration(False)
        time.sleep(0.002)


@pytest.fixture
def watcher(tmp_path):
    path = tmp_path / "doc.md"
    path.write_text("hello\n", encoding="utf-8")
    watcher = FileWatcher(Gio.File.new_for_path(str(path)))
    # Only the fed events, not the real monitor's: inotify reports the
    # write above during the spin, which turned a fed DELETED back into a
    # reload on Linux.
    watcher._monitor.cancel()
    fired = []
    watcher.connect("reload-needed", lambda *_: fired.append("reload"))
    watcher.connect("file-missing", lambda *_: fired.append("missing"))

    def feed(*events, then_ms=filewatch.DEBOUNCE_MS + 150):
        for event in events:
            watcher._on_changed(None, None, None, event)
        _spin(then_ms)
        return fired

    yield feed
    watcher.close()


def test_one_save_is_one_reload(watcher):
    """inotify's in-place save: the hint lands inside the debounce."""
    assert watcher(E.CHANGED, E.CHANGES_DONE_HINT) == ["reload"]


def test_a_late_changes_done_hint_does_not_reload_again(watcher):
    """kqueue's in-place save: GIO synthesises the hint two seconds after
    the change, long after the debounce has reloaded for it (#45)."""
    assert watcher(E.ATTRIBUTE_CHANGED, E.CHANGED) == ["reload"]
    assert watcher(E.CHANGES_DONE_HINT) == ["reload"]


def test_save_by_rename_is_one_reload(watcher):
    assert watcher(E.DELETED, E.CREATED, E.CHANGES_DONE_HINT) == ["reload"]


def test_a_late_hint_after_a_delete_leaves_the_file_missing(watcher):
    assert watcher(E.DELETED) == ["missing"]
    assert watcher(E.CHANGES_DONE_HINT) == ["missing"]
