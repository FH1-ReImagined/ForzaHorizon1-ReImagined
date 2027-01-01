"""Play, Setup and About pages."""
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import (GITHUB_URL, PRIVACY_URL, PUBLIC_SERVER, __version__, browser, build_env, builder, datafolder,
               dlccheck, errors, fan_dlc, game, installer, paths, pins, shader_prebuild, vcruntime, vr)
from ..config import Config
from . import theme, workers
from .challenges_card import ChallengesCard
from .fan_dlc_notice import FanDlcNotice
from .prebuild_notice import PrebuildNotice
from .widgets import Disclosure, Hero, SpinBox, StatusRow, card, label, page_tabs


def scroll_page(title, lead):
    """A page scaffold: returns (outer scroll widget, inner layout)."""
    inner = QWidget()
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(0, 0, 12, 24)
    lay.setSpacing(14)
    if title:
        t = QLabel(title)
        t.setObjectName("pageTitle")
        lay.addWidget(t)
    if lead:
        lay.addWidget(label(lead, "pageLead"))
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sc.setWidget(inner)
    return sc, lay


def open_folder(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    browser.open_url(QUrl.fromLocalFile(str(path)))


def build_button_text(state):
    """The text of the Build button for a build_status() state (the one place it is spelled; the
    sentence under a build error names the button with it)."""
    return {"stale": "Rebuild", "partial": "Resume build", "built": "Rebuild"}.get(state, "Build")


def human_time(seconds):
    m = int(seconds // 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


# Setup > Build > Prebuild shaders, after "Optional." or, before the first run, "Recommended." (Vulkan) or "Recommended
# on this PC." (the Direct3D 12 the launcher chose for the Intel Vulkan driver): shader_prebuild's "recommended" state.
PREBUILD_LEAD = ("Builds the graphics pipelines the game uses before you play, so that new "
                 "places, cars and cameras do not stutter the first time you see them. The shaders "
                 "come from your own game files. Takes from seconds to a few minutes, depending on the "
                 "graphics driver; the game window opens and stays black meanwhile. Offered again "
                 "after a graphics driver, launcher or graphics setting change.")


class IntelDriverNotice(QFrame):
    """Setup and Play: the Intel iGPU's Vulkan driver is below 1.3 (#672), or Windows can't load Vulkan on any card
    (#1282). On Windows "Use Direct3D 12" switches the Graphics API, as the Settings banner's "Use recommended" does,
    and without Vulkan also turns off what would start the game on it; nothing changes by itself.
    Once, after a driver change took that problem away while the launcher's Direct3D 12 is still set, it offers
    "Use Vulkan" or "Keep Direct3D 12" instead (Config.vulkan_offer_text); the answer is kept."""

    def __init__(self, cfg: Config, window):
        super().__init__()
        self.cfg, self.window = cfg, window
        self.setObjectName("intelDriverNotice")
        self.setStyleSheet(f"#intelDriverNotice {{ border: 1px solid {theme.ORANGE}; border-radius: 8px; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(12)
        self.text = label("", "")
        self.text.setTextFormat(Qt.PlainText)
        row.addWidget(self.text, 1)
        self.use_d3d12 = QPushButton("Use Direct3D 12")
        self.use_d3d12.clicked.connect(self.apply)
        row.addWidget(self.use_d3d12, 0, Qt.AlignVCenter)
        self.use_vulkan = QPushButton("Use Vulkan")
        self.use_vulkan.clicked.connect(lambda: self.answer(True))
        row.addWidget(self.use_vulkan, 0, Qt.AlignVCenter)
        self.keep_d3d12 = QPushButton("Keep Direct3D 12")
        self.keep_d3d12.clicked.connect(lambda: self.answer(False))
        row.addWidget(self.keep_d3d12, 0, Qt.AlignVCenter)
        self.hide()

    def refresh(self):
        text = self.cfg.vulkan_warning()
        offer = "" if text else self.cfg.vulkan_offer_text()
        self.text.setText(text or offer)
        self.use_d3d12.setVisible(bool(self.cfg.vulkan_fix()))
        self.use_vulkan.setVisible(bool(offer))
        self.keep_d3d12.setVisible(bool(offer))
        self.setVisible(bool(text or offer))

    def apply(self):
        fix = self.cfg.use_vulkan_fix()
        if not fix:
            return self.refresh()
        self._store(fix)
        from .. import antialiasing
        notes = ["Graphics API: Direct3D 12 (Settings > Graphics)"] if "gpu_backend" in fix else []
        if "fh1_upscaler" in fix:
            notes.append("NVIDIA DLSS is off, as it needs Vulkan")
        if "present_effect" in fix:
            notes.append("FSR 1 instead of FSR 3, which needs Vulkan")
        if "forza_antialiasing" in fix:
            notes.append(antialiasing.for_backend_note(self.cfg.settings))
        self.window.status(". ".join(notes), False)

    def answer(self, use):
        if not self.cfg.vulkan_offer_text():
            return self.refresh()
        self._store(self.cfg.answer_vulkan_offer(use))
        self.window.status("Graphics API: Vulkan (Settings > Graphics)" if use else
                           "Graphics API: Direct3D 12 kept (Settings > Graphics)", False)

    def _store(self, fix):
        """Save the change, show it on the Settings page, and refresh the notices and the Prebuild shaders card."""
        from .. import schema
        settings = getattr(self.window, "settings", None)
        if settings is not None:
            settings.apply_external({k: v for k, v in fix.items() if k in schema.BY_KEY})   # shows it there
            settings.flush()
        else:
            try:
                self.cfg.save()
            except OSError as e:
                self.window.status(f"Could not save launcher settings: {e}", True)
        self.window.refresh_intel_driver_notices()


# ================================================================== Play ==================

class PlayPage(QWidget):
    preset_requested = Signal()
    goto_setup = Signal()
    play_requested = Signal()
    play_vr_requested = Signal()

    def __init__(self, cfg: Config, window):
        super().__init__()
        self.cfg, self.window = cfg, window
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sc, lay = scroll_page("Play", "")
        # The banner's height follows the page's width (Hero.heightForWidth). With the page's
        # content close to the window's height, a scroll bar that comes and goes changes that
        # width, so the height, so whether the bar is needed: Qt's scroll area then recursed until
        # the stack ran out (a crash on Windows with the Challenges card's height). A bar that is
        # always there keeps the width the same.
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        outer.addWidget(sc)
        # the title is part of the banner; hide the text title on this page
        lay.itemAt(0).widget().hide()
        lay.addWidget(Hero())
        self.intel_driver = IntelDriverNotice(cfg, window)
        lay.addWidget(self.intel_driver)
        from .offline_notice import OfflineNotice
        self.offline_notice = OfflineNotice(cfg)   # Offline because Online features is off
        lay.addWidget(self.offline_notice)
        # The fan-made unicorn cars pack (offer 1975) is installed: Single Player never loads (#771).
        self.fan_dlc = FanDlcNotice(cfg, window)
        self.fan_dlc.moved.connect(self.show_message)
        lay.addWidget(self.fan_dlc)
        self.prebuild = PrebuildNotice(cfg, window)   # Prebuild shaders has never run (#1258)
        lay.addWidget(self.prebuild)
        self.warn = label("", "warn")
        self.warn.hide()
        lay.addWidget(self.warn)

        self._clock_probe = None
        self._clock_checked = 0.0
        self.clock_notice = label("", "warn")
        self.clock_notice.setTextFormat(Qt.PlainText)
        self.clock_notice.hide()
        lay.addWidget(self.clock_notice)
        self.clock_guide = QPushButton("Steam Deck GPU clock guide")
        self.clock_guide.setObjectName("link")
        self.clock_guide.clicked.connect(lambda: browser.open_url(
            QUrl(GITHUB_URL + "/blob/main/docs/steam_deck.md#manual-gpu-clock")))
        self.clock_guide.hide()
        lay.addWidget(self.clock_guide, 0, Qt.AlignLeft)

        self.tuning_notice = label("Native car tuning is enabled, but its resources are missing. "
                                   "Open Setup and press Build with Title Update 4 selected.", "warn")
        self.tuning_notice.setTextFormat(Qt.PlainText)
        self.tuning_notice.hide()
        lay.addWidget(self.tuning_notice)
        self.tuning_setup = QPushButton("Open Setup → Build")
        self.tuning_setup.setObjectName("link")
        self.tuning_setup.clicked.connect(self.goto_setup.emit)
        self.tuning_setup.hide()
        lay.addWidget(self.tuning_setup, 0, Qt.AlignLeft)

        # The play card: one big Play (Play in VR and Stop beside it), what the game is doing, and
        # the four things it needs at a glance.
        c, cl = card(margins=(24, 22, 24, 20), spacing=14)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.play = QPushButton("Play")
        self.play.setObjectName("play")
        self.play.setCursor(Qt.PointingHandCursor)
        self.play.clicked.connect(self._clicked)
        row.addWidget(self.play)
        self.preset = QPushButton("Play preset")
        self.preset.clicked.connect(self.preset_requested.emit)
        row.addWidget(self.preset, 0, Qt.AlignVCenter)
        self.play_vr = QPushButton("Play in VR")
        self.play_vr.setCursor(Qt.PointingHandCursor)
        self.play_vr.setToolTip("Experimental: starts the game in your VR headset.")
        self.play_vr.clicked.connect(self.play_vr_requested.emit)
        self.play_vr.hide()
        row.addWidget(self.play_vr, 0, Qt.AlignVCenter)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(window.stop_game)
        self.stop.hide()
        row.addWidget(self.stop, 0, Qt.AlignVCenter)
        row.addStretch(1)
        cl.addLayout(row)
        # Where Play starts: FH1's Colorado, or an imported FM4 circuit (#648, experimental). Hidden
        # until a circuit is imported (Mods > Mods), so nothing changes for anyone else.
        from .fm4_tracks import TrackPicker
        self.track_picker = TrackPicker(cfg)
        cl.addWidget(self.track_picker)
        self.vr_note = label("VR is experimental: it is playable, but expect rough edges. "
                             "Take a break if you feel motion sickness.", "warn")
        self.vr_note.hide()
        cl.addWidget(self.vr_note)
        self.msg = label("", "muted")
        self.msg.hide()
        cl.addWidget(self.msg)
        self.crash_report = QPushButton("Review crash report…")
        self.crash_report.setObjectName("link")
        self.crash_report.hide()
        self.crash_report.clicked.connect(window.review_crash_report)
        cl.addWidget(self.crash_report, 0, Qt.AlignLeft)
        self.shader_label = label("", "muted")
        self.shader_label.hide()
        cl.addWidget(self.shader_label)
        self.shader_progress = QProgressBar()
        self.shader_progress.setTextVisible(False)
        self.shader_progress.setMaximumHeight(10)
        self.shader_progress.hide()
        cl.addWidget(self.shader_progress)
        sep = QFrame()
        sep.setObjectName("separator")
        sep.setFixedHeight(1)
        cl.addWidget(sep)
        grid = QGridLayout()
        grid.setHorizontalSpacing(28)
        grid.setVerticalSpacing(10)
        self.r_files = StatusRow("Game files")
        self.r_build = StatusRow("Game")
        self.r_dlc = StatusRow("DLC")
        self.r_online = StatusRow("Online")
        for i, r in enumerate((self.r_files, self.r_build, self.r_dlc, self.r_online)):
            grid.addWidget(r, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        cl.addLayout(grid)
        lay.addWidget(c)
        # Troubleshooting stays one click away, under the card.
        links = QHBoxLayout()
        links.setSpacing(22)
        logs = QPushButton("Open log folder")
        logs.setObjectName("link")
        logs.setToolTip("Open the game's data folder, with forza.log.")
        logs.clicked.connect(lambda: open_folder(cfg.data_home()))
        links.addWidget(logs)
        launcher_logs = QPushButton("Open launcher log folder")
        launcher_logs.setObjectName("link")
        launcher_logs.setToolTip("Open the folder containing launcher.log (launcher errors and tracebacks).")
        launcher_logs.clicked.connect(lambda: open_folder(paths.launcher_log().parent))
        links.addWidget(launcher_logs)
        links.addStretch(1)
        lay.addLayout(links)
        self.challenges = ChallengesCard(cfg)   # daily and weekly challenges (forza-live #1)
        lay.addWidget(self.challenges)
        self.install_details = Disclosure("Installation details")
        self.install_paths = label("", "help")
        self.install_paths.setTextFormat(Qt.PlainText)
        self.install_details.content.addWidget(self.install_paths)
        lay.addWidget(self.install_details)
        lay.addStretch(1)
        self.mode = "setup"
        self._keep_warn = False

    def _clicked(self):
        if self.mode == "setup":
            self.goto_setup.emit()
        else:
            self.play_requested.emit()

    def _clock_result(self, result):
        self._clock_probe.deleteLater()
        self._clock_probe = None
        text = result.warning() if result is not None else ""
        self.clock_notice.setText(text)
        self.clock_notice.setVisible(bool(text))
        self.clock_guide.setVisible(bool(text))

    def show_dlc(self):
        """The DLC row; what is wrong with the packs comes from Setup's check."""
        n = game.installed_dlc(self.cfg)
        setup = getattr(self.window, "setup", None)     # not there yet while the window is built
        wrong = dlccheck.state_summary(*setup.dlc_state()) if setup is not None else ""
        self.r_dlc.set(None if self.fan_dlc.packages or wrong or not n else True,
                       f"{n} DLC package(s) installed" +
                       (f" · {wrong}: install again in Setup" if wrong else "") +
                       (" · a fan-made pack that stops Single Player loading" if self.fan_dlc.packages else "")
                       if n else "None installed (optional): add them in Setup.")

    def refresh(self):
        if sys.platform == "linux" and self._clock_probe is None and time.monotonic() - self._clock_checked > 5:
            from .. import deck_clock
            self._clock_checked = time.monotonic()
            self._clock_probe = workers.Probe(deck_clock.check, "read Deck GPU clock", self)
            self._clock_probe.result.connect(self._clock_result)
            self._clock_probe.start()
        cfg = self.cfg
        self.intel_driver.refresh()
        self.offline_notice.refresh()
        self.track_picker.refresh()
        root = cfg.game_files()
        if (root / "default.xex").is_file():
            files_ok, files_msg = installer.check_game_folder(root)
            if files_ok:
                files_msg = "Ready"
        else:
            files_ok, files_msg = False, "Not set up yet: open Setup."
        self.r_files.set(files_ok, files_msg)
        state, detail = builder.build_status(cfg.data_home(), cfg["tu_package"])
        install, looked = game.find_game(cfg)
        self.prebuild.refresh(install if files_ok else None)
        tuning_needs_build = install is not None and game.native_tuning_needs_build(cfg, install)
        if tuning_needs_build:
            self.tuning_notice.setText(game.native_tuning_warning(cfg, install))
        self.tuning_notice.setVisible(tuning_needs_build)
        self.tuning_setup.setVisible(tuning_needs_build)
        if install is not None:
            self.r_build.set(True if state != "stale" else None,
                             f"{game.game_version(install)}" +
                             (" · Update available in Setup" if state == "stale" else
                              " · Ready to play (tuning unavailable)" if tuning_needs_build else " · Ready to play"))
        else:
            self.r_build.set(False if state != "partial" else None, detail + " Open Setup and press Build.")
        self.fan_dlc.refresh()
        self.show_dlc()
        mode = cfg.online["mode"]
        self.r_online.set(True, {
            "public": "Public server",
            "local": "Local server on this PC (only you)",
            "custom": "Your server: " + (cfg.online.get("custom_server") or "(no address set)"),
            "offline": "Offline",
        }[mode] + "   (Online > Servers)")
        details = [f"Game files: {root}", f"Saves and data: {cfg.data_home()}"]
        if install:
            details.append(f"Game executable: {install.exe}")
        if mode == "public":
            details.append(f"Online server: {PUBLIC_SERVER}")
        self.install_paths.setText("\n".join(details))
        self.challenges.refresh()
        ready = files_ok and install is not None
        save_page = getattr(self.window, 'saves', None)
        if self.window._crash_probe is not None:
            self.play.setText("Reading crash report…")
            self.play.setEnabled(False)
            self.stop.hide()
        elif save_page is not None and save_page.busy():
            self.play.setText("Preparing saves…")
            self.play.setEnabled(False)
            self.stop.setText("Cancel")
            self.stop.show()
        elif self.window._dlss_task is not None:
            self.play.setText("Preparing DLSS…")
            self.play.setEnabled(False)
            self.stop.setText("Cancel")
            self.stop.show()
        elif self.window.running():
            self.stop.setText("Stop")
            warmup = getattr(self.window, "_shader_warmup_status", None)
            self.play.setText("Preparing shaders…" if warmup and warmup.active else "Playing...")
            self.play.setEnabled(False)
            self.stop.show()
        else:
            self.stop.setText("Stop")
            self.stop.hide()
            self.play.setEnabled(True)
            if ready:
                self.mode = "play"
                self.play.setText("Play")
            else:
                self.mode = "setup"
                self.play.setText("Set up the game")
        self.play_vr.setVisible(self.mode == "play" and self.play.isEnabled() and ready
                                and vr.detect() is not None)
        self.vr_note.setVisible(self.play_vr.isVisibleTo(self))
        if not self._keep_warn:
            self.warn.setVisible(False)

    def clear_message(self):
        self._keep_warn = False
        self.warn.hide()
        self.msg.setText("")
        self.msg.hide()

    def set_shader_warmup(self, status):
        active = status is not None and status.active
        self.shader_label.setVisible(active)
        self.shader_progress.setVisible(active)
        if active:
            self.shader_label.setText(status.message)
            self.shader_progress.setRange(0, status.total)
            self.shader_progress.setValue(status.done)
            self.play.setText("Preparing shaders…")
        elif self.window.running():
            self.play.setText("Playing...")

    def show_message(self, text, warn=False, keep=False):
        """A warning stays until the next start: refresh() runs right after it and used to hide
        it, so a game that failed to start left no trace but a stale "The game is running"."""
        if warn:
            self._keep_warn = keep
            self.msg.setText("")
            self.msg.hide()
            self.warn.setText(text)
            self.warn.show()
        else:
            self.msg.setText(text)
            self.msg.setVisible(bool(text))


# ================================================================== Setup =================

class StepCard:
    """A numbered card with a title, status line and a body layout."""

    def __init__(self, number, title, lead):
        self.frame, self.lay = card(margins=(24, 24, 24, 24), spacing=20)
        head = QHBoxLayout()
        head.setSpacing(14)
        n = QLabel(str(number))
        n.setFixedSize(30, 30)
        n.setAlignment(Qt.AlignCenter)
        n.setStyleSheet(f"background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {theme.GRAD_START}, stop:1 {theme.RUST});"
                        f"color: {theme.INK}; font-family: \"{theme.HEADLINE}\"; font-size: 15px; font-weight: 800; "
                        "border-radius: 15px;")
        head.addWidget(n)
        t = label(title)
        t.setObjectName("cardTitle")
        head.addWidget(t)
        head.addStretch(1)
        self.badge = QLabel("")
        head.addWidget(self.badge)
        self.lay.addLayout(head)
        self.lead = label(lead, "muted") if lead else None
        if lead:
            self.lay.addWidget(self.lead)

    def set_badge(self, text, ok):
        color = {True: theme.OK, False: theme.ERR, None: theme.ORANGE}[ok]
        self.badge.setText(text)
        self.badge.setStyleSheet(f"color: {color}; font-weight: 700;")


class WrappedCheck(QWidget):
    """A check box whose text wraps: a QCheckBox keeps its whole text on one line, and a long
    one (the Microsoft license line on Windows, in Segoe UI) forced the Setup page wider than
    the window (#26). Exposes isChecked, setChecked and toggled like a QCheckBox."""

    def __init__(self, text):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.box = QCheckBox()
        lay.addWidget(self.box, 0, Qt.AlignTop)
        self.text = label(text, "")
        self.text.setMinimumWidth(0)
        self.text.setTextInteractionFlags(Qt.NoTextInteraction)
        lay.addWidget(self.text, 1)
        self.toggled = self.box.toggled
        self.isChecked = self.box.isChecked
        self.setChecked = self.box.setChecked

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.box.toggle()
        super().mouseReleaseEvent(e)


def path_row(placeholder, on_file=None, on_dir=None, file_title="Choose a file"):
    row = QHBoxLayout()
    row.setSpacing(12)
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    row.addWidget(edit, 1)
    btns = []
    if on_file:
        b = QPushButton("Choose file")
        b.clicked.connect(on_file)
        row.addWidget(b)
        btns.append(b)
    if on_dir:
        b = QPushButton("Choose folder")
        b.clicked.connect(on_dir)
        row.addWidget(b)
        btns.append(b)
    return row, edit, btns


def portable_folder_text(cfg) -> str:
    """Setup's and Settings' line for a data folder of its own (paths.portable_root): where it is, what set
    it, and how to use another one (the folder picker is not offered then)."""
    how = datafolder.portable_reason()
    return (f"This copy keeps everything in its own data folder ({how}): settings, game files, downloads, build "
            f"and saves. Allow at least 15 GB of free space. To use another folder, {datafolder.own_folder_fix()}.")


class SetupPage(QWidget):
    changed = Signal()   # something finished: pages should refresh

    def __init__(self, cfg: Config, window):
        super().__init__()
        self.cfg, self.window = cfg, window
        self.task = None
        self._probes = {}   # key -> Probe running off the GUI thread (#124)
        self._probe_done = set()   # keys already probed: an answer that cannot be cached is not asked again
        self._dlc_state = None     # (data folder, dlccheck.installed_state) of the last check of the installed packs
        self._dlc_again = False    # they may have changed since the check that runs now began
        self._dlc_snapshot = None
        self._dlc_error = None     # (folder, message) of a DLC folder that cannot be read
        self.fail = {}   # last failure shown per message label, kept until the next run (refresh() must not wipe it)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(20)
        outer.addWidget(label("Setup", "pageTitle"))
        outer.addWidget(label("Build the game from your own copy of Forza Horizon. "
                              "No game code or data is included with the launcher.", "pageLead"))
        self.intel_driver = IntelDriverNotice(cfg, window)
        outer.addWidget(self.intel_driver)
        self.tabs = page_tabs("Setup stages")
        self.stack = QStackedWidget()
        sections = []
        for title in ("Game files", "Updates && DLC", "Build"):
            self.tabs.addTab(title)
            scroll, content = scroll_page("", "")
            content.setSpacing(20)
            self.stack.addWidget(scroll)
            sections.append(content)
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)
        outer.addWidget(self.tabs, 0, Qt.AlignLeft)
        outer.addWidget(self.stack, 1)
        lay = sections[0]

        # 0. where --------------------------------------------------------------------
        f0, l0 = card(margins=(24, 24, 24, 24), spacing=20)
        t0 = QLabel("Game and save folder")
        t0.setObjectName("cardTitle")
        l0.addWidget(t0)
        folder_help = "Your game files, downloads, build and saves live here. Allow at least 15 GB of free space."
        if cfg.portable():
            folder_help = portable_folder_text(cfg)
        elif sys.platform == "win32":
            folder_help += " Choose a folder outside Documents, Desktop and OneDrive to avoid sync and permission problems."
        l0.addWidget(label(folder_help, "help"))
        frow = QHBoxLayout()
        frow.setSpacing(12)
        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        frow.addWidget(self.folder, 1)
        self.change_btn = QPushButton("Change folder")
        self.change_btn.clicked.connect(lambda: self.change_folder())
        if cfg.portable():   # a data folder of its own is set where this copy starts (never show() a parentless button)
            self.change_btn.hide()
        frow.addWidget(self.change_btn)
        ob = QPushButton("Open")
        ob.clicked.connect(lambda: open_folder(self.cfg.data_home()))
        frow.addWidget(ob)
        l0.addLayout(frow)
        self.bar0 = QProgressBar()
        self.bar0.hide()
        l0.addWidget(self.bar0)
        self.msg0 = label("", "muted")
        l0.addWidget(self.msg0)
        lay.addWidget(f0)

        # 1. game files ---------------------------------------------------------------
        self.c1 = StepCard(1, "Your game files",
                           "Choose your Games on Demand package (the file in 4D5309C9/00007000, next to its "
                           ".data folder), your disc 1 ISO, a default.xex, or a folder you have already extracted. The base version of "
                           "the game is needed, without title updates.")
        row, self.pkg, _ = path_row("Package, default.xex or folder", self._pick_file, self._pick_dir)
        self.pkg.setText(cfg["game_package"])
        self.pkg.editingFinished.connect(self._pkg_changed)
        self.c1.lay.addLayout(row)
        self.go1 = QPushButton("Extract game files")
        self.go1.clicked.connect(self._use_game_files)
        brow = QHBoxLayout()
        brow.addWidget(self.go1)
        self.cancel1 = QPushButton("Cancel")
        self.cancel1.hide()
        self.cancel1.clicked.connect(self._cancel)
        brow.addWidget(self.cancel1)
        brow.addStretch(1)
        self.c1.lay.addLayout(brow)
        self.bar1 = QProgressBar()
        self.bar1.hide()
        self.c1.lay.addWidget(self.bar1)
        self.msg1 = label("", "muted")
        self.c1.lay.addWidget(self.msg1)
        lay.addWidget(self.c1.frame)
        lay.addStretch(1)
        lay = sections[1]

        # 2. title update -----------------------------------------------------------------
        self.ctu = StepCard(2, "Title Update 4",
                            "Recommended: needed for Horizon Rally and the 1000 Club (the Rally Expansion and the "
                            "1000 Club Expansion). Your Title Update 4 package (the file in 4D5309C9/000B0000, "
                            "update 4000D145), or a zip holding it. It is applied to your default.xex and the game "
                            "is built from that version. Optional: without it you get the base game, and the "
                            "expansions' cars but not their modes.")
        row, self.tu, _ = path_row("Title update package", self._pick_tu, None)
        self.tu.setText(cfg["tu_package"])
        self.tu.editingFinished.connect(self._tu_changed)
        self.ctu.lay.addLayout(row)
        self.msgtu = label("", "muted")
        self.ctu.lay.addWidget(self.msgtu)
        lay.addWidget(self.ctu.frame)

        # 3. DLC ------------------------------------------------------------------------
        self.c2 = StepCard(3, "DLC",
                           "The folder with your DLC: packages (4D5309C9/00000002), .zip archives of them, or a Xenia content folder (or its "
                           "00000002 folder). They are installed for the game to find; you can add more later. "
                           "Without DLC the extra cars and events are missing.")
        if cfg.portable():
            self.c2.lay.addWidget(label("Keep your own game copy and DLC files: the copies kept in this copy's data "
                                        f"folder ({cfg.data_home()}) are deleted with it, for example when the game "
                                        "is removed from the program that installed it.", "help"))
        row, self.dlc, _ = path_row("Folder of DLC", None, self._pick_dlc)
        self.dlc.setText(cfg["dlc_dir"])
        self.dlc.editingFinished.connect(self._dlc_changed)
        self.c2.lay.addLayout(row)
        self.dlclist = label("", "help")
        self.dlclist.setTextFormat(Qt.PlainText)
        self.c2.lay.addWidget(self.dlclist)
        self.dlcwarning = label("")
        self.dlcwarning.setTextFormat(Qt.PlainText)
        self.dlcwarning.setStyleSheet(f"color: {theme.ORANGE};")
        self.dlcwarning.hide()
        self.c2.lay.addWidget(self.dlcwarning)
        # What is already installed (not only the folder above): the fan-made unicorn cars pack with
        # its button, and other packages that are not the game's (#771).
        self.fan_dlc = FanDlcNotice(cfg, window)
        self.c2.lay.addWidget(self.fan_dlc)
        self.dlcinstalled = label("")
        self.dlcinstalled.setTextFormat(Qt.PlainText)
        self.dlcinstalled.setStyleSheet(f"color: {theme.ORANGE};")
        self.dlcinstalled.hide()
        self.c2.lay.addWidget(self.dlcinstalled)
        self.dlcnote = label("", "muted")
        self.dlcnote.setTextFormat(Qt.PlainText)
        self.dlcnote.hide()
        self.c2.lay.addWidget(self.dlcnote)
        self.go2 = QPushButton("Install DLC")
        self.go2.clicked.connect(self._install_dlc)
        brow = QHBoxLayout()
        brow.addWidget(self.go2)
        brow.addStretch(1)
        self.c2.lay.addLayout(brow)
        self.bar2 = QProgressBar()
        self.bar2.hide()
        self.c2.lay.addWidget(self.bar2)
        self.msg2 = label("", "muted")
        self.fan_dlc.moved.connect(self.msg2.setText)
        self.c2.lay.addWidget(self.msg2)
        lay.addWidget(self.c2.frame)
        lay.addStretch(1)
        lay = sections[2]

        # 3. build ----------------------------------------------------------------------
        self.c3 = StepCard(4, "Build the game",
                           "Build the game on this computer from your files. You can cancel and resume. "
                           "A rebuild is needed after project updates or a change to the game version.")
        self.mem_row = StatusRow("")
        self.mem_row.title.hide()
        self.c3.lay.addWidget(self.mem_row)
        self.checks = QVBoxLayout()
        self.checks.setSpacing(10)
        self.c3.lay.addLayout(self.checks)
        self.tools_msg = label("", "muted")
        self.c3.lay.addWidget(self.tools_msg)
        self.build_options = Disclosure("Build options")
        self.build_options.content.setSpacing(16)
        jrow = QHBoxLayout()
        jrow.setSpacing(16)
        jrow.addWidget(QLabel("Parallel jobs"))
        self.jobs = SpinBox()
        self.jobs.setRange(1, 64)
        self.jobs.setValue(cfg.advanced.get("build_jobs") or build_env.default_jobs())
        self.jobs.valueChanged.connect(lambda v: (cfg.advanced.__setitem__("build_jobs", v), cfg.save(),
                                                  self._update_mem()))
        jrow.addWidget(self.jobs)
        jrow.addStretch(1)
        self.build_options.content.addLayout(jrow)
        self.build_options.content.addWidget(label(
            f"A build needs about {build_env.RAM_BASE_GB:g} GB plus {build_env.RAM_PER_JOB_GB:g} GB "
            "per job. More jobs are faster; with little free memory use fewer.", "help"))
        self.lowprio = WrappedCheck("Run at low priority (the computer stays usable)")
        self.lowprio.setChecked(True)
        self.build_options.content.addWidget(self.lowprio)
        self.c3.lay.addWidget(self.build_options)
        self.ms = None
        if sys.platform == "win32":
            self.ms = WrappedCheck("I accept Microsoft's license terms for the C++ runtime and Windows SDK "
                                "(downloaded to this PC only if no Visual Studio 2022 with the C++ tools is installed)")
            self.ms.setChecked(bool(cfg.advanced.get("accept_ms_license")))
            self.ms.toggled.connect(lambda v: (cfg.advanced.__setitem__("accept_ms_license", v), cfg.save()))
            self.c3.lay.addWidget(self.ms)
            lnk = QPushButton("Read the license")
            lnk.setObjectName("link")
            lnk.clicked.connect(lambda: browser.open_url(QUrl(pins.MS_LICENSE_URL)))
            self.c3.lay.addWidget(lnk, 0, Qt.AlignLeft)
        brow = QHBoxLayout()
        self.go3 = QPushButton("Build")
        self.go3.setObjectName("play")
        self.go3.setStyleSheet("font-size: 16px; padding: 12px 40px;")
        self.go3.clicked.connect(self._build)
        brow.addWidget(self.go3)
        self.cancel3 = QPushButton("Cancel")
        self.cancel3.hide()
        self.cancel3.clicked.connect(self._cancel)
        brow.addWidget(self.cancel3)
        brow.addStretch(1)
        self.clean = QPushButton("Free disk space")
        self.clean.setToolTip("Delete the build files (about 1 GB). The game keeps working; a later rebuild starts from scratch.")
        self.clean.clicked.connect(self._clean)
        brow.addWidget(self.clean)
        self.c3.lay.addLayout(brow)
        self.bar3 = QProgressBar()
        self.bar3.setRange(0, 1000)
        self.c3.lay.addWidget(self.bar3)
        self.status3 = label("", "muted")
        self.c3.lay.addWidget(self.status3)
        # Shown under a "runtime is missing" failure: the address in the red line cannot be clicked.
        self.runtime_link = QPushButton("Open the Microsoft Visual C++ runtime download")
        self.runtime_link.setObjectName("link")
        self.runtime_link.clicked.connect(lambda: browser.open_url(QUrl(vcruntime.REDIST_URL)))
        self.runtime_link.hide()
        self.c3.lay.addWidget(self.runtime_link, 0, Qt.AlignLeft)
        self.logview = QPlainTextEdit()
        self.logview.setReadOnly(True)
        self.logview.setMaximumBlockCount(3000)
        self.logview.setFixedHeight(190)
        self.logview.setStyleSheet("font-family: monospace; font-size: 11px;")
        self.build_details = Disclosure("Build log")
        self.build_details.content.addWidget(self.logview)
        self.c3.lay.addWidget(self.build_details)
        lay.addWidget(self.c3.frame)

        # 5. prebuild shaders (#226) -------------------------------------------------------
        self.c4 = StepCard(5, "Prebuild shaders", "Optional. " + PREBUILD_LEAD)
        brow = QHBoxLayout()
        self.go4 = QPushButton("Prebuild shaders")
        self.go4.clicked.connect(self._prebuild)
        brow.addWidget(self.go4)
        self.cancel4 = QPushButton("Cancel")
        self.cancel4.hide()
        self.cancel4.clicked.connect(self._cancel)
        brow.addWidget(self.cancel4)
        brow.addStretch(1)
        self.c4.lay.addLayout(brow)
        self.bar4 = QProgressBar()
        self.bar4.hide()
        self.c4.lay.addWidget(self.bar4)
        self.msg4 = label("", "muted")
        self.c4.lay.addWidget(self.msg4)
        lay.addWidget(self.c4.frame)
        lay.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.t0 = 0
        self._last = ("", 0.0)
        self.refresh()

    # ---- state ------------------------------------------------------------------------
    def busy(self):
        return ((self.task is not None and self.task.isRunning())
                or getattr(self.window, "radio_busy", lambda: False)())

    def refresh_folder(self):
        cfg = self.cfg
        home = cfg.data_home()
        self.folder.setText(str(home))
        self.change_btn.setEnabled(not self.busy() and not cfg.portable())
        notes = []
        if cfg.advanced.get("blocked_root") == str(home):
            notes.append((True, "The last build could not use this folder (access denied). "
                                + datafolder.blocked_message(home)))
        for lvl, text in datafolder.check_folder(home, cfg.game_files_ready(), writable=False):
            if lvl != "ok":
                notes.append((lvl == "error", text))
        if not self.fail.get("msg0"):
            self.msg0.setText("\n".join(t for _e, t in notes))
            self.msg0.setStyleSheet(f"color: {theme.ERR if any(e for e, _t in notes) else theme.ORANGE};")

    def refresh(self):
        cfg = self.cfg
        self.intel_driver.refresh()
        self.refresh_folder()
        root = cfg.game_files()
        have = (root / "default.xex").is_file()
        if have:
            ok, msg = installer.check_game_folder(root)
            self.c1.set_badge("Ready" if ok else "Problem", ok)
            self.msg1.setText(("Using " + str(root) + ("  -  " + msg if "different printing" in msg else "")) if ok else msg)
            self.msg1.setObjectName("muted" if ok else "bad")
        else:
            self.c1.set_badge("Needed", None)
            self.msg1.setText(self.fail.get("msg1", ""))
        if have:
            self.fail.pop("msg1", None)
        self.msg1.setStyleSheet(f"color: {theme.ERR if self.fail.get('msg1') or (have and not ok) else theme.MUTED};")
        tu = cfg["tu_package"].strip()
        got_tu = installer.title_update_cached(tu) if tu else None
        if tu and got_tu is None:
            self.ctu.set_badge("Checking", None)
            self.msgtu.setText("Checking the title update package...")
            self.msgtu.setStyleSheet(f"color: {theme.MUTED};")
            self._probe("tu:" + tu, lambda: installer.inspect_title_update(tu))
        elif tu:
            ok_tu, msg_tu = got_tu
            self.ctu.set_badge("Ready" if ok_tu else "Problem", ok_tu)
            self.msgtu.setText(msg_tu + ("  This launcher has no title update tool: reinstall it."
                                         if ok_tu and builder.title_update_script() is None else
                                         "  The game is built with Title Update 4." if ok_tu else ""))
            self.msgtu.setStyleSheet(f"color: {theme.MUTED if ok_tu else theme.ERR};")
        else:
            self.ctu.set_badge("Recommended", None)
            self.msgtu.setText("No title update: the base game is built (no Horizon Rally, no 1000 Club).")
        d = self.dlc.text().strip()
        warning = ""
        if d:
            snapshot, got = installer.dlc_snapshot(d)
            if snapshot != self._dlc_snapshot:
                # A folder can change while its worker scans, including delayed
                # Windows directory metadata. Permit a fresh probe for that state.
                self._probe_done.discard("dlc:" + d)
                self._dlc_snapshot = snapshot
            if self._dlc_error and self._dlc_error[0] == d:
                self.dlclist.setText(self._dlc_error[1])
            elif got is None:
                self.dlclist.setText("Reading the DLC folder...")
                self._probe("dlc:" + d, lambda: self._read_dlc(d))
            else:
                self.dlclist.setText(self._dlc_text(got[0], got[1]))
                warning = installer.dlc_warning(got[0], got[2])
        else:
            self.dlclist.setText("")
        self.dlcwarning.setText(warning)
        self.dlcwarning.setVisible(bool(warning))
        self.show_dlc()
        state, detail = builder.build_status(cfg.data_home(), cfg["tu_package"])
        label_for = {"built": ("Built", True), "stale": ("Rebuild needed", None), "partial": ("Unfinished", None),
                     "none": ("Not built", None), "nosource": ("Missing sources", False)}[state]
        outside = game.outside_build(cfg)
        if outside is not None:  # Play starts this checkout's build or the Advanced game_dir, not ours
            label_for = ("In use", True)
            detail = game.outside_build_text(outside) + (f" {detail}" if state == "partial" else "")
        self.c3.set_badge(*label_for)
        self.go3.setText(build_button_text(state))
        self.runtime_link.setVisible(vcruntime.REDIST_URL in (self.fail.get("status3") or ""))
        self.status3.setText(self.fail.get("status3") or detail)
        st = builder.read_state(cfg.data_home())
        if state == "built" and outside is None and st.get("seconds") and not self.fail.get("status3"):
            self.status3.setText(f"{detail} (took {human_time(st['seconds'])}, up to {st.get('peak_rss_gb', '?')} GB of memory)")
        self.clean.setVisible(state == "built" and (builder.build_dir(cfg.data_home()) / "forza-recomp" / "out").exists())
        self._refresh_checks()
        busy = self.busy()
        self.go1.setEnabled(not busy and bool(self.pkg.text().strip()))
        self.go2.setEnabled(not busy and bool(self.dlc.text().strip()))
        self.go3.setEnabled(not busy and have)
        self._refresh_prebuild(busy)
        self._pkg_kind()

    def show_dlc(self):
        """What is installed, on the DLC card."""
        home = self.cfg.data_home()
        n = game.installed_dlc(self.cfg)
        odd = fan_dlc.unrecognized(home)
        self.fan_dlc.refresh([p for p in odd if p.fan])
        wrong = fan_dlc.header_mismatches(home)
        partial, bare = self.dlc_state()
        other = "\n\n".join(t for t in (dlccheck.incomplete_text(partial), dlccheck.without_header_text(bare),
                                        fan_dlc.unknown_text([p for p in odd if not p.fan]),
                                        fan_dlc.mismatch_text(wrong, home)) if t)
        self.dlcinstalled.setText(other)
        self.dlcinstalled.setVisible(bool(other))
        note = fan_dlc.short_text(fan_dlc.short_names(home))
        self.dlcnote.setText(note)
        self.dlcnote.setVisible(bool(note))
        state = dlccheck.state_summary(partial, bare)
        self.c2.set_badge((f"{n} installed" + (f", {state}" if state else "")) if n else "Optional",
                          True if n and not odd and not wrong and not state else None)

    def _writes_packs(self):
        """Install DLC or the move of the data folder is running: the packs are half written."""
        return self.task is not None and self._bar in (self.bar0, self.bar2)

    def dlc_state(self):
        """dlccheck.installed_state of the data folder, for this page and Play, as the last check found it. Nothing
        is wrong as long as that is not known and while a job writes the packs."""
        if self._writes_packs():
            return [], []
        if self._dlc_state is not None and self._dlc_state[0] == self.cfg.data_home():
            return self._dlc_state[1]
        if "installed" not in self._probes:
            self.check_dlc()
        return [], []

    def check_dlc(self):
        """Look at the installed packs again, off the GUI thread: at the start, when Play or Setup is opened, after a
        job, a move out or a change of the data folder. Not at every refresh(). One check at a time."""
        if "installed" in self._probes or self._writes_packs():
            self._dlc_again = True
            return
        self._dlc_again = False
        home = self.cfg.data_home()
        pr = workers.Probe(lambda: dlccheck.installed_state(home), "check the installed DLC", self)
        self._probes["installed"] = pr

        def done(value):
            self._probes.pop("installed", None)
            pr.deleteLater()
            if self._dlc_again:
                self.check_dlc()
                return
            self._dlc_state = (home, value or ([], []))     # None: it failed (logged), so nothing is said
            self._show_dlc_pages()
        pr.result.connect(done)
        pr.start()

    def _show_dlc_pages(self):
        self.show_dlc()
        play = getattr(self.window, "play", None)
        if play is not None:
            play.show_dlc()

    def _refresh_prebuild(self, busy):
        g, _looked = game.find_game(self.cfg)
        state, text = shader_prebuild.card_state(self.cfg, g)
        badge = {"none": ("Optional", None), "recommended": ("Recommended", None), "stale": ("Recommended", None),
                 "done": ("Done", True), "unavailable": ("Unavailable", None),
                 "rebuild": ("Rebuild first", None)}[state]
        self.c4.set_badge(*badge)
        self.c4.lead.setText(("Optional. " if state != "recommended" else "Recommended on this PC. "
                              if self.cfg.d3d12_for_intel_driver() else "Recommended. ") + PREBUILD_LEAD)
        self.go4.setText("Prebuild again" if state in ("done", "stale") else "Prebuild shaders")
        self.go4.setEnabled(not busy and state not in ("unavailable", "rebuild"))
        if not self.fail.get("msg4") and not (busy and getattr(self, "_msg", None) is self.msg4):
            self.msg4.setText(text)
            self.msg4.setStyleSheet(f"color: {theme.ORANGE if state in ('stale', 'rebuild', 'recommended') else theme.MUTED};")

    @staticmethod
    def _dlc_text(found, skipped):
        txt = (f"{len(found)} package(s) found: " + ", ".join(n for _f, n in found[:12]) +
               (" ..." if len(found) > 12 else "")) if found else (
            "No DLC found in this folder or its subfolders. Pick the folder of your DLC packages, or a Xenia content folder.")
        if skipped:
            txt += (f"  Skipped {len(skipped)} item(s) that are not usable DLC: " +
                    ", ".join(f"{n} ({why})" for n, why in skipped[:4]) + (" ..." if len(skipped) > 4 else ""))
        return txt

    @staticmethod
    def _read_dlc(folder):
        """In a probe: the DLC folder is read (and remembered by installer); an unreadable one gives its message."""
        try:
            installer.describe_dlc_folder(folder)
            return None
        except installer.InstallError as e:
            return str(e)

    def _probe(self, key, fn):
        """Run fn off the GUI thread once per key; when it ends, refresh() shows the answer from the caches.
        An error text it returns is shown in place of the DLC list."""
        if key in self._probes or key in self._probe_done:
            return
        pr = workers.Probe(fn, "check " + key.split(":")[0], self)
        self._probes[key] = pr

        def done(value, key=key):
            self._probes.pop(key, None)
            self._probe_done.add(key)
            if key.startswith("dlc:") and isinstance(value, str):
                self._dlc_error = (key[4:], value)
            elif key.startswith("dlc:"):
                self._dlc_error = None
            self.refresh()
        pr.result.connect(done)
        pr.start()

    def _update_mem(self):
        lvl, text, _fit = build_env.memory_check(self.jobs.value())
        self.mem_row.setVisible(bool(text))
        self.mem_row.set({"ok": True, "warn": None, "error": False}[lvl], text)

    def _refresh_checks(self):
        self._update_mem()
        while self.checks.count():
            w = self.checks.takeAt(0).widget()
            if w:
                w.hide()   # out of the layout until deleteLater runs: never painted over the new rows
                w.deleteLater()
        root = self.cfg.data_home()
        tools = build_env.cached_tools(root)
        if tools is None:   # starting the programs takes seconds on Windows: not on the GUI thread (#124)
            r = StatusRow("")
            r.title.hide()
            r.set(None, "Looking for the build tools (clang, cmake, ninja)...")
            self.checks.addWidget(r)
            self.tools_msg.setText("")
            self._probe("tools:" + str(root), lambda: build_env.detect_tools(root) and None)
            return
        for lvl, text in build_env.preflight(root, (self.cfg.game_files() / "default.xex").is_file(),
                                              bool(tools.missing), self.jobs.value(), memory=False):
            r = StatusRow("")
            r.title.hide()
            r.set({"ok": True, "warn": None, "error": False}[lvl], text)
            self.checks.addWidget(r)
        if tools.problems:
            r = StatusRow("")
            r.title.hide()
            r.set(False, tools.problems[0])
            self.checks.addWidget(r)
        for h in tools.hints:
            r = StatusRow("")
            r.title.hide()
            r.set(None, h)
            self.checks.addWidget(r)
        if tools.missing:
            mb = sum(pins.SIZES_MB.get(m, 0) for m in tools.missing)
            self.tools_msg.setText(f"Missing tools ({', '.join(tools.missing)}) will be downloaded: about {mb} MB, "
                                   "checked against pinned checksums, kept in the launcher's data folder.")
        else:
            self.tools_msg.setText("Toolchain: " + "; ".join(f"{k} {v}" for k, v in tools.source.items()))

    def _pkg_kind(self):
        p = self.pkg.text().strip()
        if not p:
            self.go1.setText("Extract game files")
            return
        path = Path(p).expanduser()
        if path.is_dir() and not path.name.endswith(".data") and (path / "default.xex").is_file():
            self.go1.setText("Use this folder")
        elif path.is_file() and path.suffix.lower() == ".xex":
            self.go1.setText("Use these files")
        else:
            self.go1.setText("Extract game files")

    # ---- where the game is built ---------------------------------------------------------
    def change_folder(self, preset=None):
        """Choose the folder the game is built in (Discussion #31). Checks it (writable, space, OneDrive),
        offers to copy the saves and files of the current folder, then switches. Nothing is deleted."""
        if self.busy() or self.cfg.portable():
            return
        cfg = self.cfg
        cur = cfg.data_home()
        if preset is None:
            d = QFileDialog.getExistingDirectory(self, "Folder to build the game in", str(cur.parent))
            if not d:
                return
            new = datafolder.normalize_choice(d)
        else:
            new = Path(preset)
        if os.path.normcase(os.path.abspath(new)) == os.path.normcase(os.path.abspath(cur)):
            return
        game_dir = cur / "game"
        own_game = (game_dir / "default.xex").is_file() and not cfg.d.get("game_root", "").strip()
        user_bytes = datafolder.estimate_move(cur, True, False)
        game_bytes = datafolder.estimate_move(cur, False, True) if own_game else 0
        copy_user = copy_game = False
        if user_bytes > 1 << 20:
            box = QMessageBox(self)
            box.setWindowTitle("Move to the new folder")
            box.setText(f"New folder: {new}")
            box.setInformativeText(f"Copy your saves, DLC and the built game ({user_bytes / 2**30:.1f} GB) from {cur} "
                                   "to the new folder? The old folder is not changed or deleted.")
            copy_b = box.addButton("Copy them", QMessageBox.AcceptRole)
            box.addButton("Start empty", QMessageBox.DestructiveRole)
            cancel_b = box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() in (cancel_b, None):
                return
            copy_user = box.clickedButton() is copy_b
        if own_game:
            box2 = QMessageBox(self)
            box2.setWindowTitle("Game files")
            box2.setText(f"The extracted game files ({game_bytes / 2**30:.1f} GB) are in {game_dir}.")
            odd = datafolder.unbuildable_chars(game_dir)     # (#1040) left there, a build could refuse them
            box2.setInformativeText("Copy them to the new folder too, or leave them there and use them from there?"
                                    + (f" Their folder's path has characters that the build tools cannot read on "
                                       f"this PC ({odd}): copy them." if odd else ""))
            cg = box2.addButton("Copy them", QMessageBox.AcceptRole)
            box2.addButton("Leave them there", QMessageBox.RejectRole)
            if odd:
                box2.setDefaultButton(cg)
            cancel2 = box2.addButton(QMessageBox.Cancel)
            box2.exec()
            if box2.clickedButton() in (cancel2, None):
                return
            copy_game = box2.clickedButton() is cg
        overlap = datafolder.overlap_message(cur, new) if copy_user or copy_game else ""
        if overlap:      # the copy only reads the old folder: never into it, or into a folder that holds it
            QMessageBox.warning(self, "This folder will not do", overlap + "\n\nChoose another folder.")
            return
        extra = (user_bytes if copy_user else 0) + (game_bytes if copy_game else 0)
        checks = datafolder.check_folder(new, game_files_ready=cfg.game_files_ready(), extra_gb=extra / 2**30)
        errors = [t for lvl, t in checks if lvl == "error"]
        warns = [t for lvl, t in checks if lvl == "warn"]
        if errors:
            QMessageBox.warning(self, "This folder will not do", "\n\n".join(errors) + "\n\nChoose another folder.")
            return
        if warns and QMessageBox.question(self, "Use this folder anyway?", "\n\n".join(warns)) != QMessageBox.Yes:
            return

        def switch():
            cfg.advanced["data_root"] = str(new)
            if own_game and not copy_game:
                cfg["game_root"] = str(game_dir)
            cfg.advanced["blocked_root"] = ""
            cfg.advanced["data_root_asked"] = True
            cfg.save()   # writes nothing into either folder's in-game graphics file (the record is the old folder's)
            # The new folder's file is what the game runs there: taken in (the file wins), said once, and the
            # Settings page shows it (#1092).
            take = getattr(self.window, "_import_ingame_graphics", None)
            if callable(take):
                take()
                self.window.settings.rebuild()   # the page also names the folder
            else:
                from .. import ingame
                ingame.import_pending(cfg)

        if copy_user or copy_game:
            t = workers.move_task(cur, new, copy_user, copy_game)

            def done(ok, _msg):
                if ok:
                    switch()
            t.done.connect(done)
            self._start(t, self.bar0, self.cancel1, self.msg0)
            return
        err = datafolder.probe_writable(new)
        if err:
            QMessageBox.warning(self, "This folder will not do", datafolder.blocked_message(new, err))
            return
        switch()
        self.msg0.setText(f"The game will be built in {new}.")
        self.refresh()
        self.changed.emit()

    def offer_move(self):
        """Once, at start (Windows): the v0.1.x folder Documents\\forza is still in use and looks risky
        (OneDrive, not writable, or the last build was denied access): offer the new default."""
        cfg = self.cfg
        if cfg.portable():   # a data folder of its own: not Documents\forza, and not moved from here
            return
        cur = cfg.data_home()
        if self.busy() or cfg.advanced.get("data_root") or cfg.advanced.get("data_root_asked") \
                or not datafolder.is_legacy_default(cur):
            return
        why = datafolder.in_onedrive(cur)
        if not why and cfg.advanced.get("blocked_root") == str(cur):
            why = "the last build could not use it (access denied)"
        if not why:
            err = datafolder.probe_writable(cur)
            why = f"Windows does not let the launcher write there ({err})" if err else None
        if not why:
            return
        new = datafolder.local_data_home()
        target = f"The new default is {new}."
        if datafolder.unbuildable_chars(new):     # (#1040) never offer a folder the build would refuse
            new = Path(datafolder._other_than(new))
            target = f"A safer folder is {new}."
        box = QMessageBox(self)
        box.setWindowTitle("Move the game's folder?")
        box.setText(f"The game's data folder is {cur}, and that is a risky place: {why}.")
        box.setInformativeText(
            f"OneDrive, antivirus software or Windows Controlled folder access can block a build there (\"access "
            f"denied\"). {target} Your saves and files can be copied; nothing in the old folder "
            "is changed or deleted.")
        move = box.addButton("Choose what to move", QMessageBox.AcceptRole)
        keep = box.addButton("Keep this folder", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is move:
            self.change_folder(new)
        elif box.clickedButton() is keep:
            cfg.advanced["data_root_asked"] = True
            cfg.save()

    # ---- step 1 ------------------------------------------------------------------------
    def _pick_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Games on Demand package, disc ISO or default.xex",
                                           self.pkg.text() or str(Path.home()))
        if f:
            self.pkg.setText(f)
            self._pkg_changed()

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Extracted game folder or package folder",
                                             self.pkg.text() or str(Path.home()))
        if d:
            self.pkg.setText(d)
            self._pkg_changed()

    def _pkg_changed(self):
        self.cfg["game_package"] = self.pkg.text().strip()
        self.cfg.save()
        self.refresh()

    def _use_game_files(self):
        p = Path(self.pkg.text().strip()).expanduser()
        self.cfg["game_package"] = str(p)
        home = self.cfg.data_home()
        odd = datafolder.unbuildable_chars(home)       # (#1040) the data folder first, in play_blocker's order:
        if odd:                                         # nothing is extracted into it, and no game files are
            self._show_fail("msg1", self.msg1, datafolder.unbuildable_message(home, odd))   # kept for it
            return
        if p.is_file() and p.suffix.lower() == ".xex" or (p.is_dir() and (p / "default.xex").is_file()
                                                         and not p.name.endswith(".data")):
            folder = p.parent if p.is_file() else p
            odd = datafolder.unbuildable_chars(folder)      # (#1040) the build and the game could not use it
            if odd:
                self._show_fail("msg1", self.msg1, datafolder.game_files_unbuildable_message(folder, odd))
                return

            def use(ok, msg, folder=folder):   # runs before _finished, which refreshes
                if ok:
                    self.cfg["game_root"] = str(folder)
                    self.cfg.save()

            # the executable of another printing of the game is compared with the supported one: seconds
            t = workers.verify_task(str(folder))
            t.done.connect(use)
            self._start(t, self.bar1, self.cancel1, self.msg1)
            return
        try:
            installer.resolve_package(str(p))
        except installer.InstallError as e:
            self._show_fail("msg1", self.msg1, str(e))
            return
        dest = self.cfg.data_home() / "game"
        if (dest / "default.xex").is_file():
            if QMessageBox.question(self, "Replace game files", f"{dest} already holds game files. Replace them?") \
                    != QMessageBox.Yes:
                return
        self.cfg["game_root"] = ""
        self.cfg.save()
        self._start(workers.extract_task(str(p), dest), self.bar1, self.cancel1, self.msg1)

    # ---- title update ----------------------------------------------------------------------
    def _pick_tu(self):
        f, _ = QFileDialog.getOpenFileName(self, "Title update package", self.tu.text() or str(Path.home()))
        if f:
            self.tu.setText(f)
            self._tu_changed()

    def _tu_changed(self):
        self.cfg["tu_package"] = self.tu.text().strip()
        self.cfg.save()
        self.refresh()

    # ---- step 2 ------------------------------------------------------------------------
    def _pick_dlc(self):
        d = QFileDialog.getExistingDirectory(self, "Folder of DLC (packages or a Xenia content folder)", self.dlc.text() or str(Path.home()))
        if d:
            self.dlc.setText(d)
            self._dlc_changed()

    def _dlc_changed(self):
        self._dlc_error = None
        self._probe_done = {k for k in self._probe_done if not k.startswith("dlc:")}
        self.cfg["dlc_dir"] = self.dlc.text().strip()
        self.cfg.save()
        self.refresh()

    def _install_dlc(self):
        self._dlc_changed()
        self._start(workers.dlc_task(self.dlc.text().strip(), self.cfg.data_home()), self.bar2, None, self.msg2)

    # ---- step 3 ------------------------------------------------------------------------
    def _build(self):
        cfg = self.cfg
        root = cfg.game_files()
        ok, msg = installer.check_game_folder(root)
        if not ok:
            QMessageBox.warning(self, "Game files", msg)
            return
        tu = cfg["tu_package"].strip()
        if tu:
            ok_tu, msg_tu = installer.inspect_title_update(tu)
            if not ok_tu:
                from .widgets import literal
                QMessageBox.warning(self, "Title update",   # (msg_tu can name a file inside the zip)
                                    literal(msg_tu + "\n\nChoose a valid Title Update 4 package, or clear the field "
                                            "to build the base game."))
                return
        if self.ms is not None and not self.ms.isChecked():
            if not build_env.usable_vs_installed() and build_env.xwin_dirs(cfg.data_home() / "xwin") is None:
                QMessageBox.information(self, "Microsoft license",
                                        "Accept Microsoft's license for the C++ runtime and Windows SDK to continue "
                                        "(or install Visual Studio 2022 Build Tools).")
                return
        tools = build_env.detect_tools(cfg.data_home())
        if tools.problems:
            QMessageBox.warning(self, "Toolchain", tools.problems[0])
            return
        mlvl, mtext, fit = build_env.memory_check(self.jobs.value())
        if mlvl == "warn" and fit < self.jobs.value():
            ans = QMessageBox.question(
                self, "Not much free memory",
                f"{mtext}\n\nBuild with {fit} job{'s' if fit != 1 else ''} instead? It is slower but should "
                "not run out of memory. (No keeps your choice.)",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.Yes)
            if ans == QMessageBox.Cancel:
                return
            if ans == QMessageBox.Yes:
                self.jobs.setValue(fit)
        errors = [t for lvl, t in build_env.preflight(cfg.data_home(), True, bool(tools.missing), self.jobs.value())
                  if lvl == "error"]
        if errors and QMessageBox.question(self, "This computer may not manage the build",
                                           "\n".join(errors) + "\n\nTry anyway?") != QMessageBox.Yes:
            return
        opts = builder.Options(cfg.data_home(), self.jobs.value(), self.lowprio.isChecked(),
                               bool(self.ms and self.ms.isChecked()), title_update=cfg["tu_package"].strip())
        self.logview.clear()
        self.bar3.setRange(0, 1000)
        t = workers.build_task(opts, str(root))
        t.progress.connect(lambda f, d: self.bar3.setValue(int(f * 1000)))
        t.log.connect(self.logview.appendPlainText)
        self.t0 = time.time()
        self.timer.start()
        self._start(t, self.bar3, self.cancel3, self.status3, status_to=self.status3)

    def start_prebuild(self):
        """Play's note: the step as its button here starts it (not while that button is off: the card says why)."""
        self.tabs.setCurrentIndex(2)
        if self.go4.isEnabled():
            self._prebuild()
        QTimer.singleShot(0, self._show_prebuild)   # once the tab and the progress bar have their place

    def _show_prebuild(self):
        """Scroll to the step: it is the last card of its tab, below the window's edge."""
        area = self.c4.frame.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(self.c4.frame)

    def _prebuild(self):
        if getattr(self.window, "running", lambda: False)():
            QMessageBox.information(self, "Prebuild shaders", "Close the game first: the prebuild starts it.")
            return
        if hasattr(self.window, "_import_ingame_graphics"):
            self.window._import_ingame_graphics()
        self.bar4.setRange(0, 1000)
        t = workers.prebuild_task(self.cfg)
        self._start(t, self.bar4, self.cancel4, self.msg4)

    def _clean(self):
        if QMessageBox.question(self, "Free disk space",
                                "Delete the build files? The game keeps working. If the project updates, "
                                "the next build starts from scratch.") == QMessageBox.Yes:
            freed = builder.clean_build_tree(self.cfg.data_home())
            self.status3.setText(f"Freed up to {freed / 2**30:.1f} GB.")
            self.refresh()

    def _tick(self):
        if self.busy() and self.t0:
            text, frac = self._last
            el = time.time() - self.t0
            eta = ""
            if 0.26 < frac < 0.95:
                rem = el * (0.95 - frac) / max(frac - 0.24, 0.01)
                eta = f", about {human_time(rem)} left"
            self.status3.setText(f"{text}  ({human_time(el)} elapsed{eta})")

    # ---- running a task -----------------------------------------------------------------
    def _start(self, task, bar, cancel_btn, msg, status_to=None):
        if self.busy():
            return
        self.tabs.setCurrentIndex(2 if bar in (self.bar3, self.bar4) else 1 if bar is self.bar2 else 0)
        self.task = task
        self.fail.clear()
        self.runtime_link.hide()   # it belongs to the failure just cleared; refresh() does not run during a task
        self._bar, self._cancel_btn, self._msg = bar, cancel_btn, msg
        bar.show()
        bar.setValue(0)
        if cancel_btn:
            cancel_btn.show()
        msg.setStyleSheet(f"color: {theme.MUTED};")
        if bar is not self.bar3:
            task.progress.connect(lambda f, d, bar=bar, msg=msg: (bar.setRange(0, 1000), bar.setValue(int(f * 1000)),
                                                                   msg.setText(d[-90:])))
        task.status.connect(lambda s: self._set_status(s))
        task.done.connect(self._finished)
        for b in (self.go1, self.go2, self.go3, self.go4):
            b.setEnabled(False)
        task.start()
        self.window.set_busy(True)
        if self._writes_packs():
            self._dlc_state = None
            self._dlc_again = True      # a check that runs now has seen the packs half written
            self._show_dlc_pages()

    def _set_status(self, s):
        self._last = (s, self._last[1])
        self._msg.setText(s)
        if self._bar is self.bar3:
            self._tick()

    def _show_fail(self, key, label_widget, message):
        """Show a failure in red and keep it there: refresh() runs right after a task ends and
        used to wipe the message, so a failed extraction just looked like the bar vanishing."""
        self.fail[key] = message
        label_widget.setTextFormat(Qt.PlainText)
        label_widget.setText(message)
        label_widget.setStyleSheet(f"color: {theme.ERR};")

    def _finished(self, ok, message):
        failure_title = errors.title(getattr(self.task, "name", "setup"))
        self.timer.stop()
        self._bar.setVisible(self._bar is self.bar3)
        if self._cancel_btn:
            self._cancel_btn.hide()
        key = {id(self.msg0): "msg0", id(self.msg1): "msg1", id(self.msg2): "msg2", id(self.status3): "status3",
               id(self.msg4): "msg4"}.get(id(self._msg), "msg")
        failed = not ok and message != "Cancelled."
        warn = ok and bool(getattr(self.task, "warning", False))
        blocked = bool(getattr(self.task, "blocked", False))
        unbuildable = bool(getattr(self.task, "unbuildable", False))   # (read now: self.task is cleared below)
        busy = bool(getattr(self.task, "busy", False))
        # a path the build tools cannot read (#1040) is not "access denied": nothing is kept for the card or the
        # move offer, but the "Choose another folder now?" question below is asked all the same
        if blocked and not unbuildable:
            self.cfg.advanced["blocked_root"] = str(self.cfg.data_home())
            self.cfg.save()
        elif ok and self._bar is self.bar3 and self.cfg.advanced.get("blocked_root"):
            self.cfg.advanced["blocked_root"] = ""
            self.cfg.save()
        if failed and self._bar is self.bar3 and not blocked and not busy:
            # The button after this failure (refresh() below sets it from the same state).
            label = build_button_text(builder.build_status(self.cfg.data_home(), self.cfg["tu_package"])[0])
            message += f"\nAfter addressing the error, use {label} to retry."
        if failed:
            self.tabs.setCurrentIndex(2 if self._bar in (self.bar3, self.bar4) else 1 if self._bar is self.bar2 else 0)
            self._show_fail(key, self._msg, message)
            if self._bar is self.bar3:
                self.build_details.set_expanded(True)
        else:
            self._msg.setText(message)
            self._msg.setStyleSheet(f"color: {theme.ORANGE if warn else theme.OK if ok else theme.MUTED};")
        # keep the QThread object alive until its run() has really returned
        self._zombies = [z for z in getattr(self, "_zombies", []) if z.isRunning()] + [self.task]
        self.task = None
        self.window.set_busy(False)
        build_env.forget_tools()   # a build or download may have changed what is installed
        self._dlc_error = None
        self._probe_done.clear()
        self.check_dlc()
        self.refresh()
        self.changed.emit()
        if failed and blocked:
            title = "The folder cannot be used" if unbuildable else "The folder is blocked"   # (#1040)
            if QMessageBox.question(self, title, errors.dialog_text(message + "\n\nChoose another folder now?")) \
                    == QMessageBox.Yes:
                self.change_folder()
        elif failed:
            QMessageBox.warning(self, failure_title, errors.dialog_text(message))
        elif warn:
            from .widgets import literal
            QMessageBox.warning(self, "Damaged DLC", literal(message))   # the names of the packages

    def _cancel(self):
        if self.task:
            self.task.cancel()
            self._msg.setText("Cancelling...")


# ================================================================== About =================

class AboutPage(QWidget):
    def __init__(self, cfg: Config, window):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sc, lay = scroll_page("About", "")
        outer.addWidget(sc)
        head = QHBoxLayout()
        head.setSpacing(18)
        logo = QLabel()
        pm = QPixmap(str(paths.asset("logo-mark.png")))
        if not pm.isNull():
            ratio = self.devicePixelRatioF() or 1
            scaled = pm.scaledToHeight(int(64 * ratio), Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(ratio)
            logo.setPixmap(scaled)
        head.addWidget(logo)
        col = QVBoxLayout()
        t = QLabel("Forza Horizon 1: ReImagined")
        t.setStyleSheet(f"font-family: \"{theme.HEADLINE}\"; font-size: 22px; font-weight: 800; color: {theme.CREAM};")
        col.addWidget(t)
        self.ver = label("", "muted")
        col.addWidget(self.ver)
        head.addLayout(col, 1)
        lay.addLayout(head)
        c, cl = card()
        cl.addWidget(label("This launcher contains no game code and no game data. It builds the game on your "
                           "computer from your own copy of Forza Horizon (Xbox 360), which you must own.", "muted"))
        cl.addWidget(label("Forza Horizon is (c) Microsoft. This project is not affiliated with, endorsed by or "
                           "sponsored by Microsoft, Playground Games or Turn 10 Studios. It contains no game code "
                           "or assets; you must own the game.", "muted"))
        cl.addWidget(label("Free software under the GNU General Public License, version 3 or later, with an "
                           "additional permission for graphics, VR and platform components. It comes with "
                           "ABSOLUTELY NO WARRANTY.", "muted"))
        lay.addWidget(c)
        from .updates import UpdateCard
        self.updates = UpdateCard(cfg, window)
        lay.addWidget(self.updates)
        self.steam = None
        if sys.platform == "linux":
            from .steam import SteamCard
            self.steam = SteamCard(self)
            lay.addWidget(self.steam)
        for text, url in (("Project page and source", GITHUB_URL),
                          ("Releases", GITHUB_URL + "/releases/latest"),
                          ("Privacy policy", PRIVACY_URL),
                          ("License and notices", GITHUB_URL + "/blob/main/NOTICE.md"),
                          ("Report a problem", GITHUB_URL + "/issues")):
            b = QPushButton(text)
            b.setObjectName("link")
            b.clicked.connect(lambda _=False, u=url: browser.open_url(QUrl(u)))
            lay.addWidget(b, 0, Qt.AlignLeft)
        lay.addStretch(1)
        self.cfg = cfg

    def refresh(self):
        install, _ = game.find_game(self.cfg)
        self.ver.setText(f"Launcher {__version__}   -   Game: {game.game_version(install)}")
