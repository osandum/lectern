"""File I/O + Markdown parsing. Imports of markdown_it/mdit_py_plugins are
deliberately kept inside this module (not at lectern.main top level) so a
bare `lectern` launch with no file to parse doesn't pay for them.
"""
import math

from gi.repository import Gio, GLib

from .i18n import _


class DocumentLoadError(Exception):
    pass


def unescape_destination(text):
    """Percent-decode a link or image destination, or return it unchanged
    when it doesn't decode. markdown-it percent-encodes every destination
    it emits (`<my file.md>` arrives as "my%20file.md") and passes an
    author's own escapes through as written. GLib returns None for a
    malformed escape (%ZZ, %00) but PyGObject *raises* for one that
    decodes to bytes that aren't UTF-8 (%FF)."""
    try:
        return GLib.Uri.unescape_string(text) or text
    except UnicodeDecodeError:
        return text


def make_parser():
    from markdown_it import MarkdownIt
    from mdit_py_plugins.footnote import footnote_plugin
    from mdit_py_plugins.tasklists import tasklists_plugin

    # Bare URLs and email addresses become links, as GitHub's autolink
    # extension makes them. Schemeless ("fuzzy") links stay off: linkify-it
    # would otherwise link every README.md and setup.py, .md and .py both
    # being country TLDs.
    md = MarkdownIt("commonmark", {"linkify": True}).enable(["table", "strikethrough", "linkify"])
    md.linkify.set({"fuzzy_link": False})
    md.use(footnote_plugin).use(tasklists_plugin, enabled=True, label=False)
    return md


class Document:
    """Owns the Gio.File, its raw text, and the parsed syntax tree for one
    open window. `load`/`reload` are synchronous -- Markdown files are small
    enough that this is not worth doing asynchronously.
    """

    def __init__(self, gfile: Gio.File):
        self.gfile = gfile
        self.text = ""
        self.tree = None
        self._parser = None

    @property
    def parser(self):
        if self._parser is None:
            self._parser = make_parser()
        return self._parser

    @property
    def path(self):
        return self.gfile.get_path()

    @property
    def basename(self):
        return self.gfile.get_basename()

    @property
    def parent_path(self):
        parent = self.gfile.get_parent()
        return parent.get_path() if parent else None

    @property
    def title(self):
        """The document's own title: the text of its first level-1
        heading, or None if it hasn't got one. Used for the window title,
        so several open documents are told apart in the shell's window
        list -- which shows window titles, and otherwise falls back to
        the application name for every one of them.

        Only h1, and only the first: a document that opens with an h2 has
        no title in the sense meant here, and guessing from a lower level
        would promote a section heading into the document's name.
        """
        from . import tables

        if self.tree is None:
            return None
        for node in self.tree.children:
            if node.type == "heading" and node.tag == "h1":
                return tables.inline_plain_text(node) or None
        return None

    def load(self):
        """(Re)read the file from disk and re-parse it. Raises
        DocumentLoadError on failure, leaving the previous self.text/tree
        untouched so callers can keep showing the last-good content.
        """
        from markdown_it.tree import SyntaxTreeNode

        try:
            ok, contents, _etag = self.gfile.load_contents(None)
        except GLib.Error as ex:
            raise DocumentLoadError(str(ex)) from ex
        if not ok:
            raise DocumentLoadError(_("Could not read {path}").format(path=self.path))
        text = contents.decode("utf-8", errors="replace")
        tokens = self.parser.parse(text)
        self.text = text
        self.tree = SyntaxTreeNode(tokens)
        return self.tree

    reload = load

    def word_count(self):
        return len(self.text.split())

    def reading_time_minutes(self):
        return max(1, math.ceil(self.word_count() / 200))  # ~200 wpm, rounded up

    def size_bytes(self):
        try:
            info = self.gfile.query_info(
                Gio.FILE_ATTRIBUTE_STANDARD_SIZE, Gio.FileQueryInfoFlags.NONE, None
            )
            return info.get_size()
        except GLib.Error:
            return len(self.text.encode("utf-8"))
