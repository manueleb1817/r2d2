import logging
import queue
import threading
import time

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Label, RichLog, Static

from db.db_schema import setup_collections
from pipeline import DailyPipeline
from ui.log_handler import UILogHandler
from ui.screens.detail_screen import DetailScreen

_DONE = object()
_ERROR = object()

STEPS = [
    ("games",    "Games"),
    ("props",    "Props"),
    ("injuries", "Injuries"),
    ("historical_logs", "History"),
    ("b2b",      "B2B"),
    ("model",    "Model"),
    ("claude",   "Claude"),
]
STEP_ICONS = {"pending": "○", "running": "⟳", "done": "✓", "error": "✗"}
STEP_COLORS = {"pending": "dim", "running": "bold yellow", "done": "bold green", "error": "bold red"}
STAT_LABELS = {"pts": "Pts", "reb": "Reb", "ast": "Ast"}


class MainScreen(Screen):
    BINDINGS = [
        Binding("r", "run_pipeline", "Run"),
        Binding("d", "show_detail", "Detail"),
        Binding("h", "show_history", "History"),
        Binding("l", "toggle_logs", "Logs"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, game_date: str | None = None, **kwargs):
        super().__init__(**kwargs)
        self._game_date = game_date
        self._pipeline_active = False
        self._current_bets: list[dict] = []
        self._step_states: dict[str, str] = {k: "pending" for k, _ in STEPS}
        self._queue: queue.Queue = queue.Queue()

    # ------------------------------------------------------------------ #
    #  Layout — fully flat, no nested custom widgets                      #
    # ------------------------------------------------------------------ #

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="stats-bar"):
            yield Static("Games [bold blue]0[/]",      id="stat-games",   classes="stat-item")
            yield Static("Players [bold blue]0[/]",    id="stat-players", classes="stat-item")
            yield Static("Value Bets [bold green]0[/]",id="stat-bets",    classes="stat-item")
            yield Static("[bold yellow]Ready — press [R] to run[/]", id="stat-status", classes="stat-item")
        with Horizontal(id="pipeline-steps"):
            for key, label in STEPS:
                yield Static(f"○ {label}", id=f"step-{key}", classes="step-label step-pending")
        with Horizontal(id="main-content"):
            with Vertical(id="log-panel"):
                yield Label(" LOG", id="log-title")
                yield RichLog(highlight=False, markup=True, wrap=True, id="richlog")
            with Vertical(id="results-panel"):
                yield Label(" VALUE BETS", id="results-title")
                yield DataTable(id="prop-table", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#prop-table", DataTable)
        table.add_columns("Player", "Stat", "Side", "Line", "Proj", "Edge", "Conf", "Rec")
        self.set_interval(0.05, self._drain_queue)

    # ------------------------------------------------------------------ #
    #  Queue drainer — 20x/sec on main thread                             #
    # ------------------------------------------------------------------ #

    def _drain_queue(self) -> None:
        for _ in range(30):
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, tuple) and item[0] is _DONE:
                self._pipeline_done(item[1])
            elif isinstance(item, tuple) and item[0] is _ERROR:
                self._pipeline_error(item[1])
            elif isinstance(item, dict):
                self._handle_event(item)

    # ------------------------------------------------------------------ #
    #  Pipeline                                                            #
    # ------------------------------------------------------------------ #

    def action_run_pipeline(self) -> None:
        if self._pipeline_active:
            self.app.notify("Pipeline already running", severity="warning")
            return
        try:
            self._prepare_ui()
        except Exception as exc:
            self.app.notify(f"UI error: {exc}", severity="error")
            return
        self._pipeline_active = True  # only set after UI setup succeeds
        threading.Thread(target=self._pipeline_thread, daemon=True).start()

    def _prepare_ui(self) -> None:
        self.query_one("#richlog", RichLog).clear()
        self.query_one("#stat-status", Static).update("[bold yellow]Running...[/]")
        self.query_one("#stat-games",   Static).update("Games [bold blue]0[/]")
        self.query_one("#stat-players", Static).update("Players [bold blue]0[/]")
        self.query_one("#stat-bets",    Static).update("Value Bets [bold green]0[/]")
        self._step_states = {k: "pending" for k, _ in STEPS}
        for key, label in STEPS:
            self._set_step(key, "pending")
        self._log_plain("═══ Pipeline started ═══", "#30363d")

    def _pipeline_thread(self) -> None:
        ui_handler = UILogHandler(self._queue.put)
        root_logger = logging.getLogger()
        root_logger.addHandler(ui_handler)
        try:
            setup_collections()
            pipeline = DailyPipeline(on_event=self._queue.put)
            result = pipeline.run()
            self._queue.put((_DONE, result))
        except Exception as exc:
            self._queue.put((_ERROR, str(exc)))
        finally:
            root_logger.removeHandler(ui_handler)

    # ------------------------------------------------------------------ #
    #  UI updaters (called from _drain_queue on main thread)              #
    # ------------------------------------------------------------------ #

    def _handle_event(self, event: dict) -> None:
        self._log_event(event)
        self._update_step(event)

    def _pipeline_done(self, result: dict) -> None:
        self._pipeline_active = False
        bets = result.get("value_bets", [])
        raw = [b.__dict__ if hasattr(b, "__dict__") else b for b in bets]
        # Sort same order as the table so cursor_row maps correctly
        self._current_bets = sorted(raw, key=lambda b: b.get("edge", 0), reverse=True)
        self._load_table(self._current_bets)
        games = len(result.get("games", []))
        players = len({p.get("player") for p in result.get("props", [])})
        self.query_one("#stat-games",   Static).update(f"Games [bold blue]{games}[/]")
        self.query_one("#stat-players", Static).update(f"Players [bold blue]{players}[/]")
        color = "bright_green" if self._current_bets else "green"
        self.query_one("#stat-bets",    Static).update(f"Value Bets [bold {color}]{len(self._current_bets)}[/]")
        self.query_one("#stat-status",  Static).update("[bold green]Complete[/]")
        n = len(self._current_bets)
        self._log_plain(f"═══ {n} value bet{'s' if n != 1 else ''} found ═══",
                        "#3fb950" if n > 0 else "#484f58")

    def _pipeline_error(self, error: str) -> None:
        self._pipeline_active = False
        self._log_plain(f"Pipeline error: {error}", "bright_red")
        self.query_one("#stat-status", Static).update("[bold red]Error — press [R] to retry[/]")

    # ------------------------------------------------------------------ #
    #  Log helpers                                                         #
    # ------------------------------------------------------------------ #

    def _log_plain(self, msg: str, color: str = "#c9d1d9") -> None:
        self.query_one("#richlog", RichLog).write(Text(msg, style=color))

    def _log_event(self, event: dict) -> None:
        from ui.log_handler import LEVEL_TO_STATUS_MAP
        ts = time.strftime("%H:%M:%S")
        status = event.get("status", "progress")
        step = event.get("step", "")
        msg = event.get("msg", "")

        style_map = {
            "start":    ("yellow",       "START"),
            "progress": ("cyan",         "INFO "),
            "done":     ("bright_green", "DONE "),
            "error":    ("bright_red",   "ERROR"),
        }
        color, level = style_map.get(status, ("white", "INFO "))

        line = Text()
        line.append(f"[{ts}] ", style="#555555")
        line.append(f"{step[:5].upper():5} ", style="bold #444466")
        line.append(f"{level} ", style=f"bold {color}")
        line.append(msg, style="#c9d1d9")
        self.query_one("#richlog", RichLog).write(line)

    # ------------------------------------------------------------------ #
    #  Pipeline step indicators                                            #
    # ------------------------------------------------------------------ #

    def _update_step(self, event: dict) -> None:
        step = event.get("step", "")
        status = event.get("status", "")
        state = {"start": "running", "progress": "running",
                 "done": "done", "error": "error"}.get(status)
        if state and step in self._step_states:
            self._step_states[step] = state
            self._set_step(step, state)

    def _set_step(self, key: str, state: str) -> None:
        label = next((lbl for k, lbl in STEPS if k == key), key)
        icon = STEP_ICONS.get(state, "○")
        color = STEP_COLORS.get(state, "dim")
        try:
            w = self.query_one(f"#step-{key}", Static)
            w.update(f"[{color}]{icon} {label}[/]")
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    #  Results table                                                       #
    # ------------------------------------------------------------------ #

    def _load_table(self, bets: list[dict]) -> None:
        table = self.query_one("#prop-table", DataTable)
        table.clear()
        for bet in bets:  # already sorted by caller
            edge = bet.get("edge", 0)
            conf = bet.get("confidence", 0)
            e_style = "bright_green" if edge >= 0.10 else "green"
            c_style = "bright_green" if conf >= 7 else ("yellow" if conf >= 5 else "red")
            table.add_row(
                Text(bet.get("player_name", ""), style="bold"),
                Text(STAT_LABELS.get(bet.get("stat", ""), "?"), style="cyan"),
                Text(bet.get("side", ""), style="white"),
                Text(str(bet.get("line", "")), style="white"),
                Text(str(bet.get("projection", "")), style="green"),
                Text(f"{edge * 100:.1f}%", style=e_style),
                Text(f"{conf}/10", style=c_style),
                Text("★ BET" if conf >= 6 else "○ PASS",
                     style="bold bright_green" if conf >= 6 else "dim"),
            )

    def get_selected_bet(self) -> dict | None:
        table = self.query_one("#prop-table", DataTable)
        idx = table.cursor_row
        if 0 <= idx < len(self._current_bets):
            return self._current_bets[idx]
        return None

    # ------------------------------------------------------------------ #
    #  Actions                                                             #
    # ------------------------------------------------------------------ #

    def action_show_detail(self) -> None:
        bet = self.get_selected_bet()
        if bet:
            self.app.push_screen(DetailScreen(bet))
        else:
            self.app.notify("No bet selected — use ↑↓ in the table", severity="warning")

    def action_show_history(self) -> None:
        from ui.screens.history_screen import HistoryScreen
        self.app.push_screen(HistoryScreen())

    def action_toggle_logs(self) -> None:
        panel = self.query_one("#log-panel")
        panel.display = not panel.display

    def action_quit(self) -> None:
        if self._pipeline_active:
            self.app.notify("Pipeline running — press [Q] again to quit", severity="warning")
            self._pipeline_active = False
        else:
            self.app.exit()
