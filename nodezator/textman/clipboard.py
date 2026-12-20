"""Facility for copying/pasting text to/from the system clipboard.

Used by the text editing facilities (single line entries and the
text editor) so selected text can be copied, cut and pasted.

The tkinter clipboard is used as primary mechanism on desktop
platforms (it works with plain text on Windows, macOS and Linux)
and pygame.scrap is used as a fallback. If neither works, a
module-level buffer keeps the copied text available during the
application session.
"""

### module-level fallback buffer

_FALLBACK_BUFFER = ""


def _get_tk_root():
    """Return a hidden Tk root instance or None if unavailable."""
    global _TK_ROOT

    try:
        return _TK_ROOT

    except NameError:

        try:
            import tkinter

            root = tkinter.Tk()
            root.withdraw()

        except Exception:
            _TK_ROOT = None
            return None

        _TK_ROOT = root
        return root


def copy_text(text):
    """Copy given text to system clipboard (best effort)."""
    global _FALLBACK_BUFFER

    if not isinstance(text, str):
        text = str(text)

    _FALLBACK_BUFFER = text

    copied = False

    root = _get_tk_root()

    if root is not None:
        try:
            root.clipboard_clear()
            root.clipboard_append(text)
            root.update()
            copied = True
        except Exception:
            pass

    if not copied:
        try:
            import pygame.scrap

            pygame.scrap.init()
            pygame.scrap.put(pygame.scrap.SCRAP_TEXT, text.encode("utf-8"))
        except Exception:
            pass

    return text


def paste_text():
    """Return text from system clipboard (best effort)."""
    global _FALLBACK_BUFFER

    text = None

    root = _get_tk_root()

    if root is not None:
        try:
            text = root.clipboard_get()
        except Exception:
            text = None

    if text is None:
        try:
            import pygame.scrap

            raw = pygame.scrap.get(pygame.scrap.SCRAP_TEXT)
            if raw:
                text = raw.decode("utf-8", errors="replace").rstrip("\x00")
        except Exception:
            text = None

    if text is None:
        text = _FALLBACK_BUFFER

    return text or ""