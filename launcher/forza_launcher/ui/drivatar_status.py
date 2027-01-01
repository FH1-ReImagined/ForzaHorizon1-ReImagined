"""Gameplay's local class progress and confirmed reset."""
from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QPushButton, QWidget

from .. import drivatar, game, saves
from .widgets import label


class DrivatarStatus(QWidget):
    def __init__(self, cfg, window, row, card, scroll):
        super().__init__()
        self.cfg, self.window, self.row, self.card = cfg, window, row, card
        self.scroll = scroll
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        self.status = label("", "help")
        layout.addWidget(self.status, 1)
        self.reset = QPushButton("Reset profile…")
        self.reset.setAccessibleName("Reset all Drivatar classes")
        self.reset.clicked.connect(self._confirm)
        layout.addWidget(self.reset, 0, Qt.AlignVCenter)
        self.timer = QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.refresh)
        scroll.installEventFilter(self)
        self.refresh()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show:
            self.refresh()
            self.timer.start()
        elif event.type() == QEvent.Hide:
            self.timer.stop()
        return False

    def _show(self, text, summary=None):
        self.summary = summary
        self.status.setText(text)
        self.reset.setEnabled(bool(summary and summary.writable))

    def refresh(self):
        install, _ = game.find_game(self.cfg)
        visible = drivatar.supported(self.cfg, install)
        self.card.setVisible(visible)
        self.row.setVisible(visible)  # Settings search skips hidden rows.
        if not visible or not self.scroll.isVisible():
            return self._show("")
        self.row.set_available(not drivatar.manual(self.cfg),
                               "Advanced settings or the environment control drivatar_profile.")
        if self.window.start_blocked():
            return self._show("Close the game and finish pending tasks to view or reset your profile.")
        try:
            summary = drivatar.read(self.cfg)
        except (ValueError, OSError, OverflowError, saves.SaveError):
            return self._show("Can’t verify this profile or its folder. The file will be kept.")
        if summary is None:
            return self._show("No class samples saved. Each class needs 12 braking and 12 cornering samples.")
        lines = []
        for name, brake, corner in summary.rows:
            state = "Ready" if min(brake, corner) >= drivatar.MIN_SAMPLES else "Needs 12 of each"
            lines.append(f"Class {name}   ·   {brake} braking   ·   {corner} cornering   ·   {state}")
        if not summary.writable:
            lines.append("This profile is read-only.")
        self._show("\n".join(lines), summary)

    def _confirm(self):
        selected = self.summary
        if selected is None or not selected.writable or self.window.start_blocked():
            return
        answer = QMessageBox.question(
            self, "Reset Drivatar profile?",
            "Delete the braking and cornering summaries for all classes in this profile? "
            "Your game saves and older driving summaries will be kept. This cannot be undone.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            if self.window.start_blocked() or not drivatar.supported(self.cfg, game.find_game(self.cfg)[0]):
                raise saves.SaveError("The game started or the build changed. Try again when it is idle.")
            drivatar.reset(self.cfg, selected)
        except (ValueError, OSError, OverflowError, saves.SaveError):
            self.window.status("Could not reset the Drivatar profile. Check the profile and close the game.", True)
        self.refresh()
