"""Local recording preview and MP4 export in the launcher Gallery."""
from bisect import bisect_right
from datetime import datetime
from pathlib import Path
import time

from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QListView, QListWidgetItem, QMessageBox, QPushButton, QSlider,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import replay_clips, saves


class ExportTask(QThread):
    message = Signal(str)

    def __init__(self, clip, destination, ffmpeg, parent):
        super().__init__(parent)
        self.clip, self.destination, self.ffmpeg = clip, destination, ffmpeg

    def run(self):
        try:
            replay_clips.export_mp4(self.clip, self.destination, self.ffmpeg,
                                    self.isInterruptionRequested)
            self.message.emit(f"Exported to {self.destination}")
        except (ValueError, OSError) as exc:
            self.message.emit(str(exc))


class ClipsPage(QWidget):
    idle = Signal()

    def __init__(self, cfg):
        super().__init__()
        self.cfg, self.shots, self.task = cfg, [], None
        self.frame_index = -1
        self.position = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.title = QLabel("Recorded clips")
        self.title.setObjectName("cardTitle")
        header.addWidget(self.title)
        self.details = QLabel()
        self.details.setObjectName("muted")
        header.addWidget(self.details, 1)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)
        self.list = QListWidget()
        self.list.setObjectName("catalogGrid")
        self.list.setViewMode(QListView.IconMode)
        self.list.setFlow(QListView.LeftToRight)
        self.list.setWrapping(False)
        self.list.setMovement(QListView.Static)
        self.list.setIconSize(QSize(124, 70))
        self.list.setGridSize(QSize(146, 103))
        self.list.setFixedHeight(123)
        self.list.setAccessibleName("Recorded shots")
        self.list.currentRowChanged.connect(self.select)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setMinimumSize(160, 90)
        self.image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.image.setStyleSheet("background: #140f0c; border-radius: 8px;")
        self.image.setAccessibleName("Shot preview")
        layout.addWidget(self.image, 3)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        actions = QHBoxLayout()
        self.play = QPushButton("Play")
        self.play.clicked.connect(self.toggle_play)
        self.export = QPushButton("Export MP4…")
        self.export.setObjectName("primary")
        self.export.clicked.connect(self.export_current)
        self.play.setEnabled(False)
        self.export.setEnabled(False)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setAccessibleName("Preview position")
        self.seek.valueChanged.connect(self.seek_to)
        self.clock = QLabel()
        self.clock.setObjectName("muted")
        actions.addWidget(self.play)
        actions.addWidget(self.seek, 1)
        actions.addWidget(self.clock)
        actions.addSpacing(8)
        actions.addWidget(self.export)
        layout.addLayout(actions)
        layout.addWidget(self.list)
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setInterval(35)
        self.timer.timeout.connect(self.advance)

    def refresh(self):
        if self.task:
            return
        try:
            self.shots, skipped = replay_clips.discover(saves.profile_for(self.cfg).root / "creator-shots")
        except (ValueError, RuntimeError, OSError) as exc:
            self.shots = []
            self.list.clear()
            self.status.setText(str(exc))
            return
        previous = self.list.currentItem()
        selected_path = previous.data(Qt.UserRole) if previous else None
        self.list.clear()
        selected = 0
        for i, shot in enumerate(self.shots):
            date = datetime.fromtimestamp(shot.modified)
            thumbnail = shot.frame(len(shot.frames_ms) // 2)
            pix = QPixmap() if replay_clips._linked(thumbnail) else QPixmap(str(thumbnail))
            item = QListWidgetItem(QIcon(pix.scaled(self.list.iconSize(), Qt.KeepAspectRatio,
                                                     Qt.SmoothTransformation)) if not pix.isNull() else QIcon(),
                                   date.strftime("%H:%M:%S") + f"  ·  {shot.duration_ms / 1000:.1f} s")
            item.setData(Qt.UserRole, shot.path)
            item.setToolTip(date.strftime("%d %b %Y, %H:%M:%S"))
            self.list.addItem(item)
            if shot.path == selected_path:
                selected = i
        self.list.setVisible(bool(self.shots))
        self.list.setCurrentRow(selected if self.shots else -1)
        if not self.shots:
            self.select(-1)
        self.status.setText("" if self.shots else "No clips yet. In Instant Replay, start and stop Record Shot.")
        if skipped:
            self.status.setText(f"{skipped} recorded shot(s) could not be read.")

    def select(self, row):
        self.stop_play()
        self.frame_index = -1
        self.position = 0
        self.image.clear()
        valid = 0 <= row < len(self.shots)
        self.play.setEnabled(valid)
        self.export.setEnabled(valid and not self.task)
        self.seek.setEnabled(valid)
        self.details.clear()
        self.clock.clear()
        if valid:
            shot = self.shots[row]
            date = datetime.fromtimestamp(shot.modified).strftime("%d %b %Y")
            self.details.setText(f"{date}   ·   {shot.width} × {shot.height}")
            self.seek.setRange(0, shot.duration_ms)
            self.seek.setValue(0)
            self.update_clock()
            self.show_frame(0)

    def update_clock(self):
        self.clock.setText(f"{self.position / 1000:.1f} / {self.seek.maximum() / 1000:.1f} s")

    def seek_to(self, value):
        row = self.list.currentRow()
        if row < 0 or row >= len(self.shots):
            return
        self.position = value
        self.start_time = time.monotonic() - value / 1000
        self.show_frame(bisect_right(self.shots[row].frames_ms, value) - 1)
        self.update_clock()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.frame_index >= 0:
            index, self.frame_index = self.frame_index, -1
            self.show_frame(index)

    def show_frame(self, index):
        if index == self.frame_index:
            return
        shot = self.shots[self.list.currentRow()]
        path = shot.frame(index)
        pix = QPixmap(str(path)) if not replay_clips._linked(path) else QPixmap()
        self.frame_index = index
        if pix.isNull():
            self.image.setText("Recorded frame unavailable")
        else:
            self.image.setPixmap(pix.scaled(self.image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def stop_play(self):
        self.timer.stop()
        self.play.setText("Play")

    def toggle_play(self):
        if self.timer.isActive():
            self.stop_play()
        else:
            if self.position >= self.seek.maximum():
                self.seek.setValue(0)
            self.start_time = time.monotonic() - self.position / 1000
            self.play.setText("Pause")
            self.timer.start()

    def advance(self):
        shot = self.shots[self.list.currentRow()]
        elapsed = (time.monotonic() - self.start_time) * 1000
        self.position = min(int(elapsed), shot.duration_ms)
        self.seek.blockSignals(True)
        self.seek.setValue(self.position)
        self.seek.blockSignals(False)
        self.update_clock()
        self.show_frame(bisect_right(shot.frames_ms, self.position) - 1)
        if elapsed >= shot.duration_ms:
            self.stop_play()

    def hideEvent(self, event):
        self.stop_play()
        super().hideEvent(event)

    def export_current(self):
        row = self.list.currentRow()
        if row < 0 or self.task:
            return
        ffmpeg = replay_clips.encoder(self.cfg)
        if not ffmpeg:
            ffmpeg, _ = QFileDialog.getOpenFileName(self, "Locate FFmpeg to export video")
            if not ffmpeg:
                return
            self.cfg.d["clip_ffmpeg"] = ffmpeg
            self.cfg.save()
        clip = self.shots[row]
        default = datetime.fromtimestamp(clip.modified).strftime("Forza-shot-%Y%m%d-%H%M%S.mp4")
        name, _ = QFileDialog.getSaveFileName(self, "Export recorded shot", default, "MP4 video (*.mp4)")
        if not name:
            return
        destination = Path(name)
        if not destination.suffix:
            destination = destination.with_suffix(".mp4")
            if destination.exists() and QMessageBox.question(
                    self, "Replace video?", f"Replace {destination.name}?") != QMessageBox.Yes:
                return
        self.export.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.status.setText("Exporting MP4…")
        self.task = ExportTask(clip, destination, ffmpeg, self)
        self.task.message.connect(self.status.setText)
        self.task.finished.connect(self.export_finished)
        self.task.start()

    def export_finished(self):
        self.task.deleteLater()
        self.task = None
        self.refresh_button.setEnabled(True)
        self.export.setEnabled(self.list.currentRow() >= 0)
        self.idle.emit()

    def shutdown(self):
        self.stop_play()
        if self.task:
            self.task.requestInterruption()
        return self.task is None
