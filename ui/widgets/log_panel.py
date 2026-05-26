import datetime

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import RichLog, Label

MAX_LINES = 500

LEVEL_STYLES = {
    "start":    ("yellow",       "START"),
    "progress": ("cyan",         "INFO "),
    "done":     ("bright_green", "DONE "),
    "error":    ("bright_red",   "ERROR"),
    "fatal":    ("red",          "FATAL"),
}

# Map pipeline step names to human labels for the log
STEP_LABELS = {
    "games":          "GAMES",
    "props":          "PROPS",
    "injuries":       "INJ  ",
    "historical_logs":"HIST ",
    "b2b":            "B2B  ",
    "model":          "MODEL",
    "claude":         "AI   ",
    "done":           "DONE ",
}


class LogPanel(Widget):
    def compose(self) -> ComposeResult:
        yield Label(" LOG", id="log-title")
        yield RichLog(highlight=False, markup=True, wrap=True, id="richlog")

    def write_event(self, event: dict) -> None:
        log: RichLog = self.query_one("#richlog")

        ts = datetime.datetime.now().strftime("%H:%M:%S")
        status = event.get("status", "progress")
        step = event.get("step", "")
        msg = event.get("msg", "")

        style, level_label = LEVEL_STYLES.get(status, ("white", "INFO "))
        step_label = STEP_LABELS.get(step, step[:5].upper().ljust(5))

        line = Text()
        line.append(f"[{ts}] ", style="#555555")
        line.append(f"{step_label} ", style="bold #444466")
        line.append(f"{level_label} ", style=f"bold {style}")
        line.append(msg, style="#c9d1d9")

        # Extra data annotations
        data = event.get("data", {})
        if data.get("count") not in (None, "", 0):
            line.append(f"  ({data['count']})", style="#555555")
        if data.get("elapsed"):
            line.append(f"  {data['elapsed']}s", style="#555555")

        log.write(line)

    def write_plain(self, msg: str, style: str = "#c9d1d9") -> None:
        log: RichLog = self.query_one("#richlog")
        log.write(Text(msg, style=style))

    def clear(self) -> None:
        self.query_one("#richlog").clear()
