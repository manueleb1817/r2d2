from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Label

from pipeline import (STEP_B2B, STEP_CLAUDE, STEP_DONE, STEP_GAMES,
                      STEP_HISTORY, STEP_INJURIES, STEP_MODEL, STEP_PROPS)

STEPS = [
    (STEP_GAMES,    "Games"),
    (STEP_PROPS,    "Props"),
    (STEP_INJURIES, "Injuries"),
    (STEP_HISTORY,  "History"),
    (STEP_B2B,      "B2B"),
    (STEP_MODEL,    "Model"),
    (STEP_CLAUDE,   "Claude"),
]

ICONS = {"pending": "○", "running": "⟳", "done": "✓", "error": "✗"}
CLASSES = {"pending": "step-pending", "running": "step-running",
           "done": "step-done", "error": "step-error"}


class PipelineSteps(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._states: dict[str, str] = {key: "pending" for key, _ in STEPS}

    def compose(self) -> ComposeResult:
        for key, label in STEPS:
            yield Label(f"○ {label}", id=f"step-{key}", classes="step-label step-pending")

    def handle_event(self, event: dict) -> None:
        step = event.get("step", "")
        status = event.get("status", "")

        state = {
            "start": "running",
            "progress": "running",
            "done": "done",
            "error": "error",
        }.get(status)

        if state and step in self._states:
            self._states[step] = state
            self._update_label(step, state)

        # Mark all steps done when pipeline finishes
        if step == STEP_DONE and status == "done":
            for key, _ in STEPS:
                if self._states[key] == "pending":
                    self._states[key] = "done"
                    self._update_label(key, "done")

    def _update_label(self, step: str, state: str) -> None:
        label_id = f"step-{step}"
        try:
            widget = self.query_one(f"#{label_id}", Label)
            display_name = next((lbl for key, lbl in STEPS if key == step), step)
            icon = ICONS[state]
            widget.update(f"{icon} {display_name}")
            # Remove all state classes and apply the right one
            for cls in CLASSES.values():
                widget.remove_class(cls)
            widget.add_class(CLASSES[state])
        except Exception:
            pass

    def reset(self) -> None:
        self._states = {key: "pending" for key, _ in STEPS}
        for key, label in STEPS:
            self._update_label(key, "pending")
