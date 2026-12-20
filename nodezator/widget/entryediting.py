"""Mixin adding selection/clipboard/undo conveniences to entries.

Used by entry widgets which rely on an EntryCursor
(LiteralEntry and IntFloatEntry, for instance). StringEntry
offers equivalent methods implemented directly in its class.

The host class must provide:

- a 'cursor' attribute (an EntryCursor instance);
- 'rect', 'image', 'background';
- a 'draw_focused' method.
"""

### local imports

from ..pygamesetup import SERVICES_NS

from ..textman.clipboard import (
    copy_text,
    paste_text,
)

from ..translation import tr


class EntryEditingMixin:
    """Reusable selection/clipboard/undo behaviour for entries."""

    def _init_selection_state(self):
        """Set state used for deferred clipboard paste."""

        ### when the OS delivers the pasted text as a
        ### TEXTINPUT event (SDL does that on some
        ### platforms when Ctrl+V is pressed while text
        ### input is enabled), we must not paste it again
        ### manually; so, when Ctrl+V is pressed we wait a
        ### few update frames for such event before pasting
        ### manually
        self._paste_countdown = 0
        self._paste_text_cache = ""

    def _report_status(self, message):
        """Set given message as status message (best effort)."""
        try:
            SERVICES_NS.set_status_message(message)
        except Exception:
            pass

    def copy_selection(self):
        """Copy currently selected text to clipboard."""
        text = self.cursor.get_selected_text()

        if not text:
            return

        copy_text(text)
        self._report_status(
            tr("已复制 {} 个字符").format(len(text))
        )

    def cut_selection(self):
        """Copy selected text to clipboard and remove it."""
        text = self.cursor.get_selected_text()

        if not text:
            return

        copy_text(text)
        self.cursor.delete_selection()
        self._report_status(
            tr("已剪切 {} 个字符").format(len(text))
        )

    def _insert_pasted_text(self, text):
        """Insert given text in entry, replacing selection."""
        if not text:
            return

        ## entries are single line, so replace line breaks
        ## with spaces
        text = (
            text.replace("\r\n", " ")
            .replace("\n", " ")
            .replace("\r", " ")
        )

        self.cursor.add_text(text)
        self._report_status(
            tr("已粘贴 {} 个字符").format(len(text))
        )

    def paste_from_clipboard(self, deferred=False):
        """Paste clipboard text into the entry.

        Parameters
        ==========
        deferred (boolean)
            when True, the paste is postponed a few
            update frames so that, if the OS delivers the
            clipboard contents as a TEXTINPUT event (as it
            does on some platforms when Ctrl+V is pressed
            while text input is enabled), the text is not
            pasted twice.
        """
        text = paste_text()

        if not text:
            return

        if deferred:
            self._paste_text_cache = text
            self._paste_countdown = 3
            return

        self._insert_pasted_text(text)

    def _update_pending_paste(self):
        """Count down and perform any deferred paste."""

        if self._paste_countdown:

            self._paste_countdown -= 1

            if self._paste_countdown == 0:
                cached_text = self._paste_text_cache
                self._paste_text_cache = ""
                self._insert_pasted_text(cached_text)