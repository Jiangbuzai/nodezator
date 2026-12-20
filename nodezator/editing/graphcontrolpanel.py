"""Floating panel to control execution of multiple graphs on canvas.

A canvas may contain several disconnected graphs (subgraphs). This
panel lists every detected graph and provides "run"/"stop" buttons
for each one of them independently, plus buttons to run/stop all
graphs at once and a way to select all nodes of a given graph.
"""

### third-party imports

from pygame import Rect, Surface

from pygame.draw import rect as draw_rect

from pygame.locals import SRCALPHA


### local imports

from ..config import APP_REFS

from ..pygamesetup import SCREEN, SCREEN_RECT, SERVICES_NS

from ..translation import tr

from ..fontsman.cache import FONTS_DB

from ..fontsman.constants import (
    ENC_SANS_BOLD_FONT_PATH,
    ENC_SANS_BOLD_FONT_HEIGHT,
)

from ..colorsman.colors import (
    WINDOW_FG,
    WINDOW_BG,
    BUTTON_FG,
    BUTTON_BG,
    HOVERED_BUTTON_BG,
    HIGHLIGHT_COLOR,
    SHADOW_COLOR,
)

from ..graphman.multigraph import (
    STATE_IDLE,
    STATE_QUEUED,
    STATE_RUNNING,
    STATE_STOPPING,
    STATE_DONE,
    STATE_ERROR,
    STATE_STOPPED,
    BUSY_STATES,
)


### constants

PANEL_WIDTH = 310
PANEL_MARGIN = 12
PANEL_PADDING = 10
TITLE_HEIGHT = 28
TOP_BUTTONS_HEIGHT = 28
ROW_HEIGHT = 56
ROW_GAP = 6
SMALL_BUTTON_WIDTH = 50
SMALL_BUTTON_HEIGHT = 22
MAX_VISIBLE_ROWS = 8

PANEL_BG = tuple(WINDOW_BG)
TITLE_BG = tuple(BUTTON_BG)
DISABLED_BG = (60, 60, 72)
DISABLED_FG = (140, 140, 150)
ROW_BG = (64, 64, 78)
ROW_BG_ACTIVE = (48, 92, 70)
TEXT_COLOR = tuple(WINDOW_FG)

STATE_TEXT_KEYS = {
    STATE_IDLE: "Ready",
    STATE_QUEUED: "Queued",
    STATE_RUNNING: "Running...",
    STATE_STOPPING: "Stopping...",
    STATE_DONE: "Done",
    STATE_ERROR: "Error",
    STATE_STOPPED: "Stopped",
}

STATE_DOT_COLORS = {
    STATE_IDLE: (160, 160, 170),
    STATE_QUEUED: (235, 180, 70),
    STATE_RUNNING: (70, 205, 125),
    STATE_STOPPING: (235, 180, 70),
    STATE_DONE: (70, 205, 125),
    STATE_ERROR: (240, 95, 95),
    STATE_STOPPED: (160, 160, 170),
}


### helper functions


def _fit_text(font, text, max_width):
    """Truncate text with ellipsis so it fits in given width."""
    if font.size(text)[0] <= max_width:
        return text

    ellipsis = "..."

    while text and font.size(text + ellipsis)[0] > max_width:
        text = text[:-1]

    return text + ellipsis


### class definition


class GraphControlPanel:
    """Floating panel listing graphs on canvas with run/stop controls."""

    def __init__(self):
        """Set up manager, fonts and drawing state."""
        from ..graphman.multigraph import MultiGraphManager

        self.manager = MultiGraphManager()

        self.visible = False
        self.collapsed = False

        self.rect = Rect(0, 0, 0, 0)

        self.title_font = FONTS_DB[ENC_SANS_BOLD_FONT_PATH][20]
        self.text_font = FONTS_DB[ENC_SANS_BOLD_FONT_PATH][16]
        self.small_font = FONTS_DB[ENC_SANS_BOLD_FONT_PATH][14]

        self.hover_pos = (-1, -1)

        ### layout data, recalculated on demand
        self.rows_data = []
        self.title_toggle_rect = Rect(0, 0, 0, 0)
        self.run_all_rect = Rect(0, 0, 0, 0)
        self.stop_all_rect = Rect(0, 0, 0, 0)

    ### refresh / update

    def refresh(self):
        """Detect graphs on canvas and process execution outcomes."""
        gm = APP_REFS.gm

        self.manager.refresh(gm.nodes)
        self.manager.update()

        self.visible = bool(self.manager.graphs)

        if self.visible:
            self.recalculate_layout()
        else:
            self.rect.size = (0, 0)

    def update(self):
        """Per-frame update hook (main thread)."""
        self.refresh()

        try:
            self.hover_pos = SERVICES_NS.get_mouse_pos()
        except Exception:
            pass

    ### layout

    def recalculate_layout(self):
        """Compute panel and sub-rects according to current graphs."""
        graphs = self.manager.graphs

        ## position panel on top-right area of the canvas,
        ## right below the menubar

        try:
            menubar_bottom = APP_REFS.wm.menubar.rect.bottom
        except AttributeError:
            menubar_bottom = 30

        width = PANEL_WIDTH
        left = max(PANEL_MARGIN, SCREEN_RECT.right - width - PANEL_MARGIN)
        top = menubar_bottom + PANEL_MARGIN

        ## number of visible rows

        visible_rows = graphs[:MAX_VISIBLE_ROWS]
        hidden_count = len(graphs) - len(visible_rows)

        ## compute height

        height = PANEL_PADDING + TITLE_HEIGHT + 6

        if not self.collapsed:

            height += TOP_BUTTONS_HEIGHT + 8

            height += len(visible_rows) * (ROW_HEIGHT + ROW_GAP)

            if hidden_count > 0:
                height += 18

            height += PANEL_PADDING - ROW_GAP

        else:
            height += PANEL_PADDING - 4

        ## keep panel inside screen vertically (best effort)
        if top + height > SCREEN_RECT.bottom:
            top = max(menubar_bottom + 4, SCREEN_RECT.bottom - height - 4)

        self.rect = Rect(left, top, width, height)

        ## toggle button inside title bar (right side)

        self.title_toggle_rect = Rect(
            self.rect.right - PANEL_PADDING - 46,
            self.rect.top + 4,
            46,
            TITLE_HEIGHT - 8,
        )

        self.rows_data = []

        if self.collapsed:
            return

        ## top buttons: run all / stop all

        inner_left = self.rect.left + PANEL_PADDING
        inner_width = width - 2 * PANEL_PADDING

        cursor_y = self.rect.top + PANEL_PADDING + TITLE_HEIGHT + 6

        half_width = (inner_width - 8) // 2

        self.run_all_rect = Rect(
            inner_left, cursor_y, half_width, TOP_BUTTONS_HEIGHT
        )

        self.stop_all_rect = Rect(
            inner_left + half_width + 8,
            cursor_y,
            inner_width - half_width - 8,
            TOP_BUTTONS_HEIGHT,
        )

        cursor_y += TOP_BUTTONS_HEIGHT + 8

        ## one row per graph

        for subgraph in visible_rows:

            row_rect = Rect(inner_left, cursor_y, inner_width, ROW_HEIGHT)

            stop_btn = Rect(
                row_rect.right - 8 - SMALL_BUTTON_WIDTH,
                row_rect.top + ROW_HEIGHT - 8 - SMALL_BUTTON_HEIGHT,
                SMALL_BUTTON_WIDTH,
                SMALL_BUTTON_HEIGHT,
            )

            run_btn = Rect(
                stop_btn.left - 6 - SMALL_BUTTON_WIDTH,
                stop_btn.top,
                SMALL_BUTTON_WIDTH,
                SMALL_BUTTON_HEIGHT,
            )

            name_rect = Rect(
                row_rect.left + 8,
                row_rect.top + 5,
                row_rect.width - 16,
                20,
            )

            self.rows_data.append(
                (row_rect, name_rect, run_btn, stop_btn, subgraph)
            )

            cursor_y += ROW_HEIGHT + ROW_GAP

        self.hidden_count = hidden_count
        self._hidden_count_y = cursor_y

    ### mouse events

    def on_mouse_motion(self, event):
        """Track mouse position for hover feedback."""
        self.hover_pos = event.pos

    def covers(self, pos):
        """Return True if given pos is inside visible panel."""
        return self.visible and self.rect.collidepoint(pos)

    def on_mouse_click(self, event):
        """Handle click; return True if event was consumed by panel."""
        pos = event.pos

        if not self.covers(pos):
            return False

        self.recalculate_layout()

        ## title toggle (collapse/expand)

        if self.title_toggle_rect.collidepoint(pos):
            self.collapsed = not self.collapsed
            self.recalculate_layout()
            return True

        if self.collapsed:
            return True

        ## run all / stop all

        if self.run_all_rect.collidepoint(pos):
            self.manager.run_all()
            return True

        if self.stop_all_rect.collidepoint(pos):
            self.manager.stop_all()
            return True

        ## per-graph buttons

        for row_rect, name_rect, run_btn, stop_btn, subgraph in self.rows_data:

            state = self.manager.get_state(subgraph)["state"]

            if run_btn.collidepoint(pos):

                if state not in BUSY_STATES:
                    self.manager.run(subgraph.key)

                return True

            if stop_btn.collidepoint(pos):

                if state in (STATE_QUEUED, STATE_RUNNING):
                    self.manager.stop(subgraph.key)

                return True

            if name_rect.collidepoint(pos):
                self.select_graph_nodes(subgraph)
                return True

        return True

    def on_mouse_release(self, event):
        """Consume mouse release events over the panel."""
        return self.covers(event.pos)

    def select_graph_nodes(self, subgraph):
        """Select all nodes which belong to given graph."""
        ea = APP_REFS.ea

        ea.selected_objs.clear()
        ea.selected_objs.extend(subgraph.nodes)
        ea.active_obj = subgraph.nodes[-1] if subgraph.nodes else None

    ### drawing

    def draw(self):
        """Draw panel on the screen."""
        if not self.visible:
            return

        screen = SCREEN
        panel_rect = self.rect

        ## background surface with slight transparency

        bg_surf = Surface(panel_rect.size, SRCALPHA)
        bg_surf.fill((*PANEL_BG, 235))

        draw_rect(
            bg_surf,
            TITLE_BG,
            Rect(0, 0, panel_rect.width, PANEL_PADDING + TITLE_HEIGHT),
            border_radius=6,
        )

        screen.blit(bg_surf, panel_rect.topleft)

        draw_rect(screen, HIGHLIGHT_COLOR, panel_rect, 1, border_radius=6)

        ## title

        title_surf = self.title_font.render(
            _fit_text(
                self.title_font,
                "{} ({})".format(tr("Graph control"), len(self.manager.graphs)),
                panel_rect.width - 2 * PANEL_PADDING - 52,
            ),
            True,
            TEXT_COLOR,
        )

        screen.blit(
            title_surf,
            (
                panel_rect.left + PANEL_PADDING,
                panel_rect.top + PANEL_PADDING + (TITLE_HEIGHT - title_surf.get_height()) // 2,
            ),
        )

        ## collapse/expand toggle button

        toggle_label = tr("Expand") if self.collapsed else tr("Collapse")

        self._draw_button(
            screen,
            self.title_toggle_rect,
            toggle_label,
            True,
            self.title_toggle_rect.collidepoint(self.hover_pos),
            small=True,
        )

        if self.collapsed:
            return

        ## run all / stop all buttons

        any_runnable = any(
            self.manager.get_state(s)["state"] not in BUSY_STATES
            for s in self.manager.graphs
        )

        any_stoppable = self.manager.any_busy()

        self._draw_button(
            screen,
            self.run_all_rect,
            tr("Run all"),
            any_runnable,
            self.run_all_rect.collidepoint(self.hover_pos),
        )

        self._draw_button(
            screen,
            self.stop_all_rect,
            tr("Stop all"),
            any_stoppable,
            self.stop_all_rect.collidepoint(self.hover_pos),
        )

        ## rows

        for row_rect, name_rect, run_btn, stop_btn, subgraph in self.rows_data:

            state_dict = self.manager.get_state(subgraph)
            state_name = state_dict["state"]

            ## row background

            draw_rect(
                screen,
                ROW_BG_ACTIVE if state_name in (STATE_RUNNING, STATE_STOPPING) else ROW_BG,
                row_rect,
                border_radius=4,
            )

            ## status dot

            dot_center = (
                row_rect.left + 15,
                row_rect.top + 15,
            )

            dot_color = STATE_DOT_COLORS.get(state_name, STATE_DOT_COLORS[STATE_IDLE])

            from pygame.draw import circle as draw_circle

            draw_circle(screen, dot_color, dot_center, 5)

            ## name text

            name_text = "{} · {}".format(
                tr("Graph {}").format(subgraph.index + 1),
                tr("{} node(s)").format(len(subgraph.nodes)),
            )

            name_surf = self.text_font.render(
                _fit_text(
                    self.text_font,
                    name_text,
                    row_rect.width - 30,
                ),
                True,
                TEXT_COLOR,
            )

            screen.blit(
                name_surf,
                (
                    row_rect.left + 26,
                    row_rect.top + 5,
                ),
            )

            ## status text

            status_text = tr(STATE_TEXT_KEYS.get(state_name, ""))

            message = state_dict.get("message") or ""

            if message and state_name in (STATE_DONE, STATE_ERROR, STATE_STOPPED, STATE_STOPPING):
                status_text = "{} · {}".format(status_text, tr(message))

            elif message and state_name in (STATE_IDLE, STATE_QUEUED, STATE_RUNNING) and state_name != STATE_IDLE:
                status_text = "{} · {}".format(status_text, tr(message))

            status_surf = self.small_font.render(
                _fit_text(
                    self.small_font,
                    status_text,
                    run_btn.left - row_rect.left - 16,
                ),
                True,
                (200, 200, 210),
            )

            screen.blit(
                status_surf,
                (
                    row_rect.left + 26,
                    row_rect.top + ROW_HEIGHT - 8 - SMALL_BUTTON_HEIGHT + 4,
                ),
            )

            ## buttons

            can_run = state_name not in BUSY_STATES
            can_stop = state_name in (STATE_QUEUED, STATE_RUNNING)

            self._draw_button(
                screen,
                run_btn,
                tr("Run"),
                can_run,
                run_btn.collidepoint(self.hover_pos),
                small=True,
            )

            self._draw_button(
                screen,
                stop_btn,
                tr("Stop"),
                can_stop,
                stop_btn.collidepoint(self.hover_pos),
                small=True,
            )

        ## hidden graphs notice

        hidden_count = getattr(self, "hidden_count", 0)

        if hidden_count > 0:

            more_surf = self.small_font.render(
                tr("... and {} more graph(s)").format(hidden_count),
                True,
                (200, 200, 210),
            )

            screen.blit(
                more_surf,
                (
                    panel_rect.left + PANEL_PADDING,
                    self._hidden_count_y - 4,
                ),
            )

    def _draw_button(
        self,
        screen,
        rect,
        label,
        enabled,
        hovered,
        small=False,
    ):
        """Draw a button with centered label on given surface."""
        if not enabled:
            bg = DISABLED_BG
            fg = DISABLED_FG
        elif hovered:
            bg = HOVERED_BUTTON_BG
            fg = BUTTON_FG
        else:
            bg = BUTTON_BG
            fg = BUTTON_FG

        draw_rect(screen, bg, rect, border_radius=4)

        if enabled and hovered:
            draw_rect(screen, HOVERED_BUTTON_BG, rect, 1, border_radius=4)
        else:
            draw_rect(screen, SHADOW_COLOR, rect, 1, border_radius=4)

        font = self.small_font if small else self.text_font

        label_surf = font.render(
            _fit_text(font, label, rect.width - 6),
            True,
            fg,
        )

        screen.blit(
            label_surf,
            (
                rect.left + (rect.width - label_surf.get_width()) // 2,
                rect.top + (rect.height - label_surf.get_height()) // 2,
            ),
        )