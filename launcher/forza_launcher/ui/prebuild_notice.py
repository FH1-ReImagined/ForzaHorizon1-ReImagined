"""The note on Play while Prebuild shaders is recommended and has never run (#1258): new places and cars then
build their pipelines while you drive. "Prebuild shaders" opens Setup and starts the step there; "Not now" hides
the note for good (launcher.json, prebuild_notice.hidden), and the card in Setup still says Recommended."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton

from .. import shader_prebuild
from . import theme
from .widgets import label

TEXT = ("Prebuild shaders once, so that new places and cars stutter less. It takes from seconds to a few minutes, "
        "and the game window opens and stays black meanwhile.")


class PrebuildNotice(QFrame):
    prebuild = Signal()   # the window shows Setup and starts the step

    def __init__(self, cfg, window):
        super().__init__()
        self.cfg, self.window = cfg, window
        self.setObjectName("prebuildNotice")
        self.setStyleSheet(f"#prebuildNotice {{ border: 1px solid {theme.LINE}; border-radius: 8px; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(12)
        self.text = label(TEXT, "")
        self.text.setTextFormat(Qt.PlainText)
        row.addWidget(self.text, 1)
        self.go = QPushButton("Prebuild shaders")
        self.go.clicked.connect(self.prebuild.emit)
        row.addWidget(self.go, 0, Qt.AlignVCenter)
        self.later = QPushButton("Not now")
        self.later.setToolTip("Hides this note. The step stays in Setup > Build.")
        self.later.clicked.connect(self.dismiss)
        row.addWidget(self.later, 0, Qt.AlignVCenter)
        self.hide()   # refresh() shows it, once it is in a page

    def refresh(self, install):
        """install: the game Play starts (None: not built yet). Hidden during a game or a task in Setup."""
        if install is None or self.cfg.d["prebuild_notice"].get("hidden") or self._busy():
            return self.hide()
        self.setVisible(shader_prebuild.card_state(self.cfg, install)[0] == "recommended")

    def _busy(self) -> bool:
        setup = getattr(self.window, "setup", None)
        return bool(self.window.running() or (setup is not None and setup.busy()))

    def dismiss(self):
        self.cfg.d["prebuild_notice"]["hidden"] = True
        self.hide()
        try:
            self.cfg.save()
        except OSError as e:
            self.window.status(f"Could not save launcher settings: {e}", True)
