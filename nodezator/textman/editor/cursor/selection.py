"""Selection handling for the text editor cursor (Cursor class).

Adds, to the multi-line text editor cursor:

- character-wise selection (anchor + cursor position), with
  highlight drawing, copying, cutting, deleting and pasting;
- mouse support: click to place caret, click-drag to select,
  double-click to select a word;
- keyboard support in insert mode (Shift + arrows/Home/End/
  PageUp/PageDown, Ctrl+A/C/X/V/Z/Y);
- vim-like visual selection in normal mode ('v' key, plus
  'd'/'x' to delete, 'y' to copy, Esc to cancel);
- undo/redo via text snapshots (Ctrl+Z / Ctrl+Y).
"""

### standard library imports

from math import inf as INFINITY

from os import linesep

from time import time


### third-party imports

from pygame import (
    Rect,
    Surface,
)

from pygame.locals import SRCALPHA


### local imports

from ....pygamesetup import (
    SCREEN,
    SERVICES_NS,
)

from ....translation import tr

from ...clipboard import (
    copy_text,
    paste_text,
)

from ..constants import (
    EDITING_AREA_RECT,
    NUMBER_OF_VISIBLE_LINES,
)

from ..line import Line


### selection highlight color (drawn behind text)

SELECTION_BG_COLOR = (52, 101, 164)


class SelectionHandling:
    """Selection/editing conveniences for the text editor Cursor."""

    def init_selection_state(self):
        """Create state used for selection and undo/redo."""
        ## selection anchor: (row, col) tuple or None
        self.sel_anchor = None

        ## whether mouse dragging is selecting text
        self.sel_dragging = False

        ## double-click detection
        self._last_click_time = 0.0
        self._last_click_pos = (-10000, -10000)

        ## undo/redo stacks of snapshots
        ## (list of line strings, row, col)
        self._undo_stack = []
        self._redo_stack = []
        self._max_undos = 200

        ## deferred clipboard paste state (see paste_from_clipboard)
        self._paste_countdown = 0
        self._paste_text_cache = ""

    ### basic selection info

    def has_selection(self):
        """Return True if there's a non-empty selection."""
        return (
            self.sel_anchor is not None
            and self.sel_anchor != (self.row, self.col)
        )

    def clear_selection(self):
        """Cancel selection (if any)."""
        self.sel_anchor = None
        self.sel_dragging = False

    def selection_bounds(self):
        """Return normalized ((start_row, start_col), (end_row, end_col)).

        Returns None when there's no selection. The end
        position is exclusive (cursor position semantics).
        """
        if not self.has_selection():
            return None

        anchor = self.sel_anchor
        cursor = (self.row, self.col)

        if anchor <= cursor:
            return anchor, cursor

        return cursor, anchor

    def get_selected_text(self):
        """Return text within selection ("" if no selection)."""
        bounds = self.selection_bounds()

        if bounds is None:
            return ""

        (sr, sc), (er, ec) = bounds

        if sr == er:
            return self.lines[sr].get()[sc:ec]

        parts = [self.lines[sr].get()[sc:]]

        for row_index in range(sr + 1, er):
            parts.append(self.lines[row_index].get())

        parts.append(self.lines[er].get()[:ec])

        return linesep.join(parts)

    def start_or_extend_selection(self):
        """Set selection anchor at cursor if not set yet."""
        if self.sel_anchor is None:
            self.sel_anchor = (self.row, self.col)

    def select_all(self):
        """Select the whole contents of the text."""
        self.sel_anchor = (0, 0)
        self.navigate_ins(INFINITY, INFINITY)

    def select_word_at(self, row, col):
        """Select the word sitting at given row and column."""
        max_row = len(self.lines) - 1

        if row > max_row:
            row = max_row
        if row < 0:
            row = 0

        line = self.lines[row]
        text = line.get()

        if not text:
            self.set_caret(row, 0)
            self.sel_anchor = None
            return

        if col >= len(text):
            col = len(text) - 1
        if col < 0:
            col = 0

        def is_word_char(char):
            return char.isalnum() or char == "_"

        if is_word_char(text[col]):

            start = col

            while start > 0 and is_word_char(text[start - 1]):
                start -= 1

            end = col + 1

            while end < len(text) and is_word_char(text[end]):
                end += 1

        else:
            start, end = col, col + 1

        self.set_caret(row, start)
        self.sel_anchor = (row, start)
        self.set_caret(row, end)

    ### caret positioning

    def set_caret(self, row, col):
        """Place caret at given row/col, adjusting visible lines."""
        max_row = len(self.lines) - 1

        row = max(0, min(max_row, row))
        col = max(0, min(len(self.lines[row]), col))

        self.row, self.col = row, col

        top = self.top_visible_line_index

        if row < top:
            self.top_visible_line_index = row
            self.update_visible_lines()

        elif row >= top + NUMBER_OF_VISIBLE_LINES:
            self.top_visible_line_index = row - NUMBER_OF_VISIBLE_LINES + 1
            self.update_visible_lines()

        self.visible_row = row - self.top_visible_line_index

        self.reposition_ins()

    ### undo/redo

    def push_undo_snapshot(self):
        """Store current text/caret so undo() can restore it."""
        snapshot = (
            [line.get() for line in self.lines],
            self.row,
            self.col,
        )

        self._undo_stack.append(snapshot)

        if len(self._undo_stack) > self._max_undos:
            del self._undo_stack[0]

        self._redo_stack.clear()

    def _current_snapshot(self):
        return (
            [line.get() for line in self.lines],
            self.row,
            self.col,
        )

    def restore_snapshot(self, snapshot):
        """Replace editor text/caret by given snapshot."""
        lines_text, row, col = snapshot

        self.sel_anchor = None
        self.sel_dragging = False

        ## rebuild lines
        self.lines = [Line(text) for text in lines_text] or [Line("")]

        ## clamp caret position

        row = max(0, min(len(self.lines) - 1, row))
        col = max(0, min(len(self.lines[row]), col))
        self.row, self.col = row, col

        ## make cursor row the top visible line
        self.top_visible_line_index = row
        self.visible_row = 0

        ## reset horizontal scroll offset so lines start at
        ## the left edge of the editing area
        dx = EDITING_AREA_RECT.x - self.visible_lines.rect.x

        if dx:
            self.visible_lines.rect.move_ip(dx, 0)

        self.update_visible_lines()
        self.reposition_ins()
        self.edition_routine()
        self.check_editing_area()

    def undo(self):
        """Restore previous snapshot, if any."""
        if not self._undo_stack:
            return False

        self._redo_stack.append(self._current_snapshot())
        self.restore_snapshot(self._undo_stack.pop())
        return True

    def redo(self):
        """Reapply last undone snapshot, if any."""
        if not self._redo_stack:
            return False

        self._undo_stack.append(self._current_snapshot())
        self.restore_snapshot(self._redo_stack.pop())
        return True

    ### deletion of selected text

    def delete_selection(self):
        """Remove selected text, placing caret at its start.

        Returns True if something was deleted,
        False otherwise.
        """
        bounds = self.selection_bounds()

        if bounds is None:
            self.sel_anchor = None
            return False

        self.push_undo_snapshot()

        (sr, sc), (er, ec) = bounds

        if sr == er:

            line = self.lines[sr]
            del line[sc:ec]
            line.reposition_chars()

        else:

            first_line = self.lines[sr]
            last_line = self.lines[er]

            tail = last_line[ec:]

            del first_line[sc:]
            first_line.extend(tail)
            first_line.reposition_chars()

            del self.lines[sr + 1 : er + 1]

        self.sel_anchor = None
        self.sel_dragging = False

        self.set_caret(sr, sc)
        self.edition_routine()
        self.check_editing_area()
        return True

    ### clipboard

    def report_status(self, message):
        """Set given message as status message (best effort)."""
        try:
            SERVICES_NS.set_status_message(message)
        except Exception:
            pass

    def copy_selection(self):
        """Copy selected text to clipboard."""
        text = self.get_selected_text()

        if not text:
            return

        copy_text(text)
        self.report_status(
            tr("已复制 {} 个字符").format(len(text))
        )

    def cut_selection(self):
        """Copy selected text to clipboard then delete it."""
        text = self.get_selected_text()

        if not text:
            return

        copy_text(text)
        self.delete_selection()
        self.report_status(
            tr("已剪切 {} 个字符").format(len(text))
        )

    def paste_clipboard(self, text=None, deferred=False):
        """Insert given/clipboard text at caret (replacing selection).

        Parameters
        ==========
        text (None or string)
            text to insert; when None the system clipboard
            contents are used.
        deferred (boolean)
            when True, the paste is postponed a few update
            frames so that, if the OS delivers the clipboard
            contents as a TEXTINPUT event (as happens on
            some platforms when Ctrl+V is pressed while
            text input is enabled), the text isn't inserted
            twice.
        """
        if text is None:
            text = paste_text()

        if not text:
            return

        if deferred:
            self._paste_text_cache = text
            self._paste_countdown = 3
            return

        self.insert_multiline_text(text)

    def insert_multiline_text(self, text):
        """Insert text, which may contain line breaks, at caret."""
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")

        if self.has_selection():
            self.delete_selection()
        else:
            self.push_undo_snapshot()

        parts = normalized.split("\n")

        self.add_text(parts[0], push_undo=False)

        for part in parts[1:]:
            self.break_line(push_undo=False)
            self.add_text(part, push_undo=False)

        self.report_status(
            tr("已粘贴 {} 个字符").format(len(normalized))
        )

    def update_pending_paste(self):
        """Count down and perform any deferred clipboard paste."""
        if self._paste_countdown:

            self._paste_countdown -= 1

            if self._paste_countdown == 0:
                cached_text = self._paste_text_cache
                self._paste_text_cache = ""
                self.insert_multiline_text(cached_text)

    ### mouse support

    def mouse_pos_to_caret(self, pos):
        """Return (row, col) closest to given screen position."""
        x, y = pos

        char_height = Line.char_height

        rel_row = int((y - EDITING_AREA_RECT.top) // char_height)
        rel_row = max(0, min(NUMBER_OF_VISIBLE_LINES - 1, rel_row))

        row = self.top_visible_line_index + rel_row
        max_row = len(self.lines) - 1

        if row > max_row:
            row = max_row

        line = self.lines[row]
        col = len(line)

        for index, char_obj in enumerate(line):

            if x < char_obj.rect.centerx:
                col = index
                break

        return row, col

    def handle_editor_mouse_down(self, event):
        """Handle mouse button down in the editor.

        Returns True if the click happened in the editing
        area (and was handled here) or False otherwise.
        """
        pos = event.pos

        if not EDITING_AREA_RECT.collidepoint(pos):
            self.sel_dragging = False
            return False

        now = time()

        double = (
            now - self._last_click_time <= 0.45
            and abs(pos[0] - self._last_click_pos[0]) <= 5
            and abs(pos[1] - self._last_click_pos[1]) <= 5
        )

        self._last_click_time = now
        self._last_click_pos = pos

        row, col = self.mouse_pos_to_caret(pos)

        if double:
            self.select_word_at(row, col)
            self.sel_dragging = False

        else:
            self.set_caret(row, col)
            self.sel_anchor = (row, col)
            self.sel_dragging = True

        return True

    def handle_editor_mouse_motion(self, event):
        """Extend selection while dragging mouse (button pressed)."""
        if not self.sel_dragging:
            return

        buttons = getattr(event, "buttons", None)

        if buttons is not None and not buttons[0]:
            self.sel_dragging = False
            return

        row, col = self.mouse_pos_to_caret(event.pos)

        if (row, col) != (self.row, self.col):
            self.set_caret(row, col)

    def handle_editor_mouse_up(self, event):
        """Finish mouse interaction; return True if was dragging."""
        was_dragging = self.sel_dragging
        self.sel_dragging = False

        if self.sel_anchor is not None and self.sel_anchor == (self.row, self.col):
            self.sel_anchor = None

        return was_dragging

    ### drawing

    def draw_selection_on_line(self, line, row_index):
        """Draw selection highlight for given visible line.

        Must be called right before the line's characters are
        drawn, so the highlight sits behind them.
        """
        bounds = self.selection_bounds()

        if bounds is None:
            return

        (sr, sc), (er, ec) = bounds

        if row_index < sr or row_index > er:
            return

        text = line.get()
        length = len(text)

        start = sc if row_index == sr else 0
        end = ec if row_index == er else length

        start = max(0, min(length, start))
        end = max(0, min(length, end))

        if end < start:
            end = start

        y = line.rect.y
        height = Line.char_height

        if end > start:
            x0 = line[start].rect.x
            x1 = line[end - 1].rect.right
            width = max(2, x1 - x0)

        else:
            ## empty range on this row (e.g. empty line
            ## inside selection): draw a small block at
            ## the line's start/last char edge
            if length:
                if start < length:
                    x0 = line[start].rect.x
                else:
                    x0 = line[length - 1].rect.right
            else:
                x0 = line.rect.x

            width = max(3, height // 3)

        rect = Rect(x0, y, width, height)
        rect = rect.clip(EDITING_AREA_RECT)

        if rect.width and rect.height:

            ## draw a translucent overlay over the
            ## characters (so they remain readable)
            overlay = Surface(rect.size, SRCALPHA)
            overlay.fill((*SELECTION_BG_COLOR, 120))
            SCREEN.blit(overlay, rect)