"""The note on Play while Prebuild shaders is recommended and has never run (#1258): new places and cars then
build their pipelines while you drive. "Prebuild shaders" opens Setup and starts the step there; "Not now" hides
the note for good (launcher.json, prebuild_notice.hidden), and the card in Setup still says Recommended."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton

from .. import builder, datafolder, shader_prebuild
from . import theme
from .widgets import label

TEXT = ("Prebuild shaders once, so that new places and cars stutter less. It takes from seconds to a few minutes, "
        "and the game window opens and stays black meanwhile.")


class PrebuildNotice(QFrame):
    prebuild = Signal()   # the window shows Setup and starts the step

    def __init__(self, cfg, window):
        super().__init__()
        self.cfg, self.window, self.install = cfg, window, None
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
        """install: the game Play starts (None: not set up yet). Hidden while Play could not start it either."""
        self.install = install
        self.setVisible(install is not None and not self.cfg.d["prebuild_notice"].get("hidden")
                        and not self.window.start_blocked() and not self._cannot_run(install)
                        and shader_prebuild.card_state(self.cfg, install)[0] == "recommended")

    def _cannot_run(self, install) -> str:
        """Why start_game would refuse this folder, build or processor ('' when it would not)."""
        return (datafolder.folder_blocker(self.cfg) or datafolder.play_blocker(self.cfg, install)
                or builder.cpu_blocker(self.cfg.data_home(), install.dir))

    def dismiss(self):
        self.cfg.d["prebuild_notice"]["hidden"] = True
        self.hide()
        try:
            self.cfg.save()
        except OSError as e:
            self.window.status(f"Could not save launcher settings: {e}", True)
