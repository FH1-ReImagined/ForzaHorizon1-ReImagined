"""The main window: a sidebar of sections (Play, Library, Mods, Online, Controls, Settings, Setup, About),
each section's title and page tabs, and starting the game."""
import copy
import os
import sys
import threading
import time

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import (APP_NAME, __version__, browser, builder, cleanenv, coop_grant, crash_report, datafolder, errors, game,
               ingame, paths, dlss, online_features, shader_prebuild, shader_share, vcruntime)
from ..config import Config, import_toml, render_toml
from . import file_dialogs, theme
from .pages import AboutPage, PlayPage, SetupPage
from .settings_page import SettingsPage
from .gallery_page import GalleryPage
from .catalogs import CatalogsPage, CATALOG_PAGE_ID
from .controls_page import ControlsPage
from .saves_page import SavesPage
from .mods_page import ModsPage
from .texture_packs_page import TexturePacksPage
from .radio_page import RadioPage
from .servers_page import ServersPage
from .widgets import label, literal, page_tabs

MODS_PAGE_ID = 8
TEXTURE_PACKS_PAGE_ID = 9
RADIO_PAGE_ID = 10
SERVERS_PAGE_ID = 11
FM4_LAPS_PAGE_ID = 13  # Mods > FM4 laps (#648): shown once an FM4 circuit is imported
SAVES_PAGE_ID = 6
ONLINE_PAGE_ID = 12   # Online > Online: the Online settings (built by the Settings page)
SIDEBAR_WIDTH = 224

# The sidebar: (section, [(tab title, page id)], in the footer). A section of several pages shows
# them as tabs under its title. The page ids stay the stack indexes (and show_page()'s argument).
SECTIONS = [
    ("Play", [("Play", 0)], False),
    ("Library", [("Photos", 4), ("Designs && vinyls", CATALOG_PAGE_ID), ("Saves", SAVES_PAGE_ID)], False),
    ("Mods", [("Mods", MODS_PAGE_ID), ("Texture packs", TEXTURE_PACKS_PAGE_ID), ("Radio", RADIO_PAGE_ID),
              ("FM4 laps", FM4_LAPS_PAGE_ID)], False),
    ("Online", [("Online", ONLINE_PAGE_ID), ("Servers", SERVERS_PAGE_ID)], False),
    ("Controls", [("Controls", 5)], False),
    ("Settings", [("Settings", 2)], False),
    ("Setup", [("Setup", 1)], False),
    ("About", [("About", 3)], True),
]


def _hide_title(title):
    """Hide a page's title; a row it shared with buttons (Photos: Refresh) keeps them on the right."""
    title.hide()
    parent = title.parentWidget()
    stack = [parent.layout()] if parent is not None and parent.layout() is not None else []
    while stack:
        layout = stack.pop()
        index = layout.indexOf(title)
        if index >= 0:
            if isinstance(layout, QHBoxLayout):
                layout.insertStretch(index, 1)
            return
        stack.extend(layout.itemAt(i).layout() for i in range(layout.count()) if layout.itemAt(i).layout())


class VrChecklist(QDialog):
    """The first "Play in VR": three steps, and "Don't show again"."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Play in VR")
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        warning = label("VR is experimental: it is playable, but expect rough edges. "
                        "Take a break if you feel motion sickness.", "warn")
        lay.addWidget(warning)
        lay.addWidget(QLabel("Before you start:"))
        for text in ("1. Start your VR app (WiVRn, SteamVR, Meta Quest Link or Virtual Desktop) "
                     "and connect the headset.",
                     "2. Put the headset on.",
                     "3. Press Play in VR."):
            step = QLabel(text)
            step.setWordWrap(True)
            lay.addWidget(step)
        self.dont_show = QCheckBox("Don't show again")
        lay.addWidget(self.dont_show)
        buttons = QDialogButtonBox()
        go = buttons.addButton("Play in VR", QDialogButtonBox.AcceptRole)
        go.setDefault(True)
        buttons.addButton(QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)


class FirstRunImportError(RuntimeError):
    """An existing game configuration could not be imported safely."""


def _import_game_settings(cfg):
    install, _ = game.find_game(cfg)
    if not install:
        return
    toml = install.dir / "forza.toml"
    try:
        # Only a missing file is a fresh setup. A broken link or a read failure
        # must not let the first settings flush replace the existing file.
        try:
            toml.lstat()
        except FileNotFoundError:
            return
        if not toml.is_file():
            raise OSError("Expected a readable file.")
        import_toml(cfg, toml.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise FirstRunImportError(
            f"Could not import game settings from {toml}.\n\n{exc}\n\n"
            "Your file is unchanged. Check that it is readable and contains valid TOML, "
            "or move it to a backup folder to start with defaults. Then restart the launcher.") from exc


class MainWindow(QMainWindow):
    # settings a save took in from the in-game graphics file (#1092), and what its look said: shown once that save is
    # over, on this thread (a worker's save too: the custom radio build)
    _graphics_taken_in = Signal(list, list)
    # settings another launcher window saved that a save took over from launcher.json (#1062): shown the same way
    _settings_merged = Signal(list)
    # a change that could not reach that file: said at once on this thread, queued from a worker's
    _graphics_warning_said = Signal(str)

    def __init__(self, cfg: Config):
        super().__init__()
        self.cfg = cfg
        # Hardware detection can save launcher.json before _first_run. Keep the import and
        # welcome pending across an interrupted first start, just as --prepare does.
        cfg.mark_new_profile()
        # a change that could not reach the in-game graphics file is said when it happens, whichever page saved (#1092)
        self._graphics_warning_said.connect(self._graphics_warning)   # (an automatic connection: queued off this thread)
        cfg.on_graphics_warning = lambda message: self._graphics_warning_said.emit(message)   # not a bound method: cfg is deep-copied
        self._graphics_taken_in.connect(self._show_taken_in, Qt.QueuedConnection)
        cfg.on_graphics_taken_in = lambda keys, notes=(): self._graphics_taken_in.emit(
            list(keys), [[str(text), bool(error)] for text, error in notes])
        self._settings_merged.connect(self._show_merged, Qt.QueuedConnection)
        cfg.on_settings_merged = lambda keys: self._settings_merged.emit(list(keys))
        online_features.ask_at_first_window(cfg)
        if not cfg.gpu.get("vendor") and not cfg.gpu.get("checked"):
            cfg.detect_gpu()   # once: preselects the GPU's choice in Settings > Graphics (#52)
            try:
                cfg.save()
            except OSError:
                pass
        if cfg.detect_specs_at_start():   # once, and again when the graphics card changed (#206)
            try:
                cfg.save()   # a one-time change (cfg.notices, a failed try of specs.tries) is saved at once
            except OSError:
                pass
        # The Vulkan driver's API version (#672): before the first settings are written on a new
        # launcher.json (an old Intel driver gets Direct3D 12), else at each start in the background.
        self._vulkan_probe = None
        if not cfg.loaded and cfg.detect_vulkan():
            try:
                cfg.save()
            except OSError:
                pass
        if not cfg.loaded:
            _import_game_settings(cfg)  # before creating pages that can write forza.toml
        self.session = None
        self.session_plan = None
        self._last_start_error = None
        self._dlss_session_status = None
        self._shader_warmup_status = None
        self._busy = False
        self._close_after_game = False
        self._dlss_task = None
        self._dlss_prepared = None
        self._dlss_result = (False, "")
        self._close_after_dlss = False
        self._crash_probe = None
        self._crash_report = None
        self._report_context = None
        self._crash_dialog = None
        self._close_after_game = False
        self.setWindowTitle(APP_NAME)
        icon = paths.asset("forza.ico" if sys.platform == "win32" else "logo.png")
        if icon.is_file():
            self.setWindowIcon(QIcon(str(icon)))
        self.resize(1040, 760)
        self.setMinimumSize(900, 620)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(SIDEBAR_WIDTH)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 20, 0, 14)
        sl.setSpacing(2)
        sl.addLayout(self._brand())

        self.stack = QStackedWidget()
        self.play = PlayPage(cfg, self)
        self.play.preset_requested.connect(self.edit_play_preset)
        self.setup = SetupPage(cfg, self)
        self.settings = SettingsPage(cfg, self)
        self.about = AboutPage(cfg, self)
        self.gallery = GalleryPage(cfg, self)
        self.controls = ControlsPage(cfg, self)
        self.controls.haptics_changed.connect(self.update_haptics)
        self.controls.settings_requested.connect(self.show_control_settings)
        self._close_after_gallery = False
        self.gallery.idle.connect(self._gallery_idle)
        self.catalogs = CatalogsPage(cfg, self)
        self.saves = SavesPage(cfg, self)
        self.mods = ModsPage(cfg, self)
        self.texture_packs = TexturePacksPage(cfg, self)
        self.radio = RadioPage(cfg, self)
        from .fm4_tracks import Fm4LapsPage
        self.fm4_laps = Fm4LapsPage(cfg, self)
        self.servers = ServersPage(cfg, self)
        self.servers.changed.connect(self._server_chosen)
        self.play.offline_notice.went_online.connect(self._went_online)
        self.settings.attach_servers(self.servers)
        self.online = self.settings.online_page
        self._close_after_radio = False
        self.radio.idle.connect(lambda: QTimer.singleShot(0, self.close) if self._close_after_radio else None)
        self.navs = QButtonGroup(self)
        self._pages = {0: self.play, 1: self.setup, 2: self.settings, 3: self.about,
                       4: self.gallery, 5: self.controls, 6: self.saves,
                       CATALOG_PAGE_ID: self.catalogs, MODS_PAGE_ID: self.mods,
                       TEXTURE_PACKS_PAGE_ID: self.texture_packs, RADIO_PAGE_ID: self.radio,
                       SERVERS_PAGE_ID: self.servers, ONLINE_PAGE_ID: self.online,
                       FM4_LAPS_PAGE_ID: self.fm4_laps}
        # In id order, so a page's stack index is its id.
        for page in self._pages.values():
            self.stack.addWidget(page)
        # Each page's own title would repeat the section header above it.
        for page in self._pages.values():
            for title in page.findChildren(QLabel, "pageTitle"):
                _hide_title(title)
        self._section_of = {}       # page id -> index in SECTIONS
        self._last_page = {}        # section index -> the page last shown in it
        for index, (name, pages, small) in enumerate(SECTIONS):
            if small:
                sl.addStretch(1)
            btn = QPushButton(name)
            btn.setObjectName("navSmall" if small else "nav")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setAccessibleName(name)
            if len(pages) > 1:
                btn.setToolTip(" · ".join(t.replace("&&", "&") for t, _ in pages))
            self.navs.addButton(btn, pages[0][1])
            sl.addWidget(btn)
            for _title, page_id in pages:
                self._section_of[page_id] = index
        self.navs.idClicked.connect(self._nav_clicked)
        self.update_notice = QPushButton("Update available")
        self.update_notice.setObjectName("link")
        self.update_notice.setStyleSheet("margin-left: 22px; margin-right: 10px;")
        self.update_notice.hide()
        self.update_notice.clicked.connect(lambda: self.show_page(3))
        self.about.updates.available.connect(lambda tag: self.update_notice.setVisible(bool(tag)))
        sl.addWidget(self.update_notice)
        self.version = QLabel(f"Launcher {__version__}")
        self.version.setObjectName("version")
        self.version.setContentsMargins(22, 6, 10, 0)
        self.version.setWordWrap(True)
        sl.addWidget(self.version)
        h.addWidget(side)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(26, 18, 16, 0)
        bl.setSpacing(16)
        bl.addWidget(self._section_header())
        bl.addWidget(self.stack, 1)
        self.footer = QLabel("")
        self.footer.setTextFormat(Qt.PlainText)   # task messages: file names, server words
        self.footer.setObjectName("muted")
        self.footer.setWordWrap(True)
        self.footer.hide()
        bl.addWidget(self.footer)
        h.addWidget(body, 1)

        self.play.goto_setup.connect(lambda: self.show_page(1))
        self.play.prebuild.prebuild.connect(self._prebuild_from_play)
        self.play.play_requested.connect(lambda: self.start_game(False))
        self.play.play_vr_requested.connect(self.play_in_vr)
        self.setup.changed.connect(self.refresh_all)
        self.settings.changed.connect(self.play.refresh)
        self.poll = QTimer(self)
        self.poll.setInterval(500)
        self.poll.timeout.connect(self._poll)
        self._coop_notes = []    # what the co-op results thread applied or keeps waiting (#309)
        self._coop_thread = None
        self._coop_timer = QTimer(self)
        self._coop_timer.setInterval(500)
        self._coop_timer.timeout.connect(self._show_coop_notes)
        ask_online = self._first_run()
        try:   # no game of this launcher runs yet: a record of an earlier start's own values is over (#1092)
            ingame.forget_start_values(cfg, log=lambda t: self.status(t))
        except Exception as e:
            paths.log_error("forget the start's own values", e)
        self.show_page(0)
        self.refresh_all()
        if cfg.notices:   # one-time changes to the saved settings, e.g. the 540p scene on an entry card (#640)
            self.play.show_message(" ".join(cfg.notices))
        if getattr(cfg, "ingame_import_error", ""):
            # (the notice has every line of that look, the error's too)
            self.status(getattr(cfg, "ingame_import_notice", "") or cfg.ingame_import_error, True)
            self.play.show_message(cfg.ingame_import_error, True, keep=True)
        elif getattr(cfg, "ingame_import_notice", ""):
            # the in-game graphics settings of this data folder were taken in when the launcher started (#1092)
            self.status(cfg.ingame_import_notice, False)
        if cfg.loaded:
            from .. import gpu
            from .workers import Probe
            self._vulkan_probe = Probe(gpu.vulkan_devices, "Vulkan devices", self)
            self._vulkan_probe.result.connect(self._vulkan_result)
            self._vulkan_probe.start()
        update_result = self.show_update_result()
        self.cleanup_update_downloads()
        self._update_check_due = not paths.in_checkout() and not update_result
        if ask_online:   # startup prompts and the update check wait for the welcome
            QTimer.singleShot(0, self.show_welcome)
        else:
            self._finish_startup()

    def _finish_startup(self):
        if sys.platform == "win32":
            QTimer.singleShot(600, self.setup.offer_move)
        # (no update check for a copy RecompLauncher manages: updates come from there, updater.managed)
        if self._update_check_due and self.cfg.d["check_updates"] and not self.about.updates.managed:
            QTimer.singleShot(1500, self.about.updates.check)
        self._update_check_due = False

    def show_welcome(self):
        if self.edit_play_preset(onboarding=True):
            self._finish_startup()

    def edit_play_preset(self, onboarding=False):
        from .online_features import PlayPresetDialog
        dialog = PlayPresetDialog(self.cfg, self, onboarding=onboarding)
        try:
            if not dialog.exec():
                return False
            dialog.apply(self.cfg)
        finally:
            dialog.deleteLater()
        self.settings.rebuild()
        self.settings.flush()
        self.about.updates.automatic.setChecked(bool(self.cfg.d["check_updates"]))
        return True

    def cleanup_update_downloads(self):
        """Delete the Windows Setup of an update that is now installed, and older ones (#865). Runs at
        start and again at exit: the installer starts the new launcher while Setup is still open, and
        Windows does not let an open file be deleted."""
        from .. import updater
        try:
            updater.cleanup_downloads()
        except Exception as exc:   # tidying up never stops the launcher
            paths.log_error("update download cleanup", exc)

    def show_update_result(self):
        from .. import linux_update
        result = linux_update.consume_result()
        if result:
            self.about.updates.message.setText(result.partition(": ")[2] or result)
            self.show_page(3)
        return bool(result)

    # ---- navigation -------------------------------------------------------------------
    def _brand(self):
        """The sidebar's head: the logo mark and the name, as on the website's navbar."""
        brand = QHBoxLayout()
        brand.setContentsMargins(18, 0, 12, 12)
        brand.setSpacing(12)
        logo = QLabel()
        logo.setObjectName("brandLogo")
        logo.setAccessibleName("Forza Horizon 1: ReImagined logo")
        pm = QPixmap(str(paths.asset("logo-mark.png")))
        if pm.isNull():
            pm = QPixmap(str(paths.asset("logo.png")))
        if not pm.isNull():
            ratio = self.devicePixelRatioF() or 1
            scaled = pm.scaledToHeight(int(36 * ratio), Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(ratio)
            logo.setPixmap(scaled)
        brand.addWidget(logo, 0, Qt.AlignVCenter)
        wordmark = QWidget()
        col = QVBoxLayout(wordmark)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        a = QLabel("FORZA HORIZON 1")
        a.setObjectName("brand")
        b = QLabel("ReImagined")
        b.setObjectName("brandSub")
        col.addWidget(a)
        col.addWidget(b)
        brand.addWidget(wordmark, 1, Qt.AlignVCenter)
        return brand

    def _section_header(self):
        """The section's title and, for a section of several pages, their tabs."""
        self.header = QWidget()
        self.header.setObjectName("sectionHeader")
        lay = QVBoxLayout(self.header)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.section_title = QLabel("")
        self.section_title.setObjectName("sectionTitle")
        lay.addWidget(self.section_title)
        self.subnav = page_tabs("Pages")
        self.subnav.setObjectName("subnav")
        self.subnav.setDocumentMode(True)
        self.subnav.setCursor(Qt.PointingHandCursor)
        self.subnav.currentChanged.connect(self._subnav_changed)
        lay.addWidget(self.subnav, 0, Qt.AlignLeft)
        self._subnav_section = None
        return self.header

    def _nav_clicked(self, nav_id):
        """A section's button: the page of that section shown last (its first page at first)."""
        section = self._section_of[nav_id]
        self.show_page(self._last_page.get(section, nav_id))

    def _subnav_changed(self, index):
        if index < 0 or self._subnav_section is None:
            return
        page_id = self.subnav.tabData(index)
        if page_id is not None and self.stack.currentWidget() is not self._pages[page_id]:
            self.show_page(page_id, focus=False)

    def _show_section(self, section, page_id):
        name, pages, _small = SECTIONS[section]
        self.header.setVisible(page_id != 0)   # Play has its banner
        self.section_title.setText(name)
        self.subnav.blockSignals(True)
        # a page may hide its tab (FM4 laps until a circuit is imported)
        pages = [(t, p) for t, p in pages
                 if p == page_id or getattr(self._pages[p], "tab_visible", lambda: True)()]
        if self._subnav_section != (section, tuple(pages)):
            while self.subnav.count():
                self.subnav.removeTab(0)
            for title, pid in pages:
                self.subnav.setTabData(self.subnav.addTab(title), pid)
            self._subnav_section = (section, tuple(pages))
        for i in range(self.subnav.count()):
            if self.subnav.tabData(i) == page_id:
                self.subnav.setCurrentIndex(i)
        self.subnav.blockSignals(False)
        self.subnav.setVisible(len(pages) > 1)
        self._apply_radio_lock()

    def nav_button(self, page_id):
        """The sidebar button of the section a page belongs to."""
        return self.navs.button(SECTIONS[self._section_of[page_id]][1][0][1])

    def current_nav_button(self):
        page = self.stack.currentWidget()
        return next((self.nav_button(i) for i, p in self._pages.items() if p is page), None)

    def show_page(self, i, focus=True):
        section = self._section_of[i]
        self._last_page[section] = i
        self.stack.setCurrentWidget(self._pages[i])
        self._show_section(section, i)
        button = self.nav_button(i)
        button.setChecked(True)
        if focus:
            button.setFocus(Qt.OtherFocusReason)
        if i in (0, 1):
            self.setup.check_dlc()      # the packs may have changed outside the launcher
        if i == 0:
            self.play.refresh()
        elif i == 1:
            self.setup.refresh()
        elif i == 3:
            self.about.refresh()
        elif i == 4:
            self.gallery.refresh()
        elif self._pages[i] is self.saves:
            self.saves.refresh()
        elif self._pages[i] is self.mods:
            self.mods.refresh()
        elif self._pages[i] is self.fm4_laps:
            self.fm4_laps.refresh()
        elif self._pages[i] is self.texture_packs:
            self.texture_packs.refresh()
        elif self._pages[i] is self.radio:
            self.radio.refresh()
        elif self._pages[i] is self.servers:
            self.servers.refresh()
        elif self._pages[i] is self.online:
            self.settings.sync_server()
        if self._pages[i] is not self.servers:
            self.servers.leave()
        self.status("")

    def _server_chosen(self):
        """The Servers page changed the server Play uses (or its list): Online > Online shows it,
        and launcher.json and forza.toml are saved now."""
        self.settings.sync_server()
        self.settings.flush()

    def _went_online(self):
        """Play's "Go online" banner (Offline because Online features was off): saved and shown on
        Online > Online and Servers."""
        self.servers.fill()
        self._server_chosen()
        self.play.show_message("Online features are on again: Play now uses the Public server.")

    def _prebuild_from_play(self):
        """Play's "Prebuild shaders" note: Setup shows the step and its progress."""
        if self.start_blocked():   # began since the note was shown
            return self.play.refresh()
        self.show_page(1)
        self.setup.start_prebuild()

    _vulkan_recheck = None          # the probe Play waits for, when the last one could not load Vulkan (#1282)
    _vulkan_rechecked = False       # it just answered: this start asks the player instead of probing again
    _vulkan_play_anyway = False     # "Play anyway" to that question, for this launcher run

    def _vulkan_blocks_start(self, vr) -> bool:
        """Windows can't load Vulkan and this start needs it (#1282): True when start_game must stop here. It asks the
        system again first, off the GUI thread (the driver may be back since the launcher started), then offers
        Direct3D 12. Never on a guess: an unknown answer starts the game."""
        from .. import gpu
        from .workers import Probe
        rechecked, self._vulkan_rechecked = self._vulkan_rechecked, False
        if not gpu.vulkan_missing() or self._vulkan_play_anyway:
            return False
        if not (vr or self.cfg.starts_on_vulkan()):
            return False
        if not rechecked:
            self.play.show_message("Checking Vulkan…")
            self._vulkan_recheck = Probe(gpu.recheck_vulkan, "Vulkan devices", self)
            self._vulkan_recheck.result.connect(self._vulkan_recheck_done)
            self._vulkan_recheck.start()
            return True
        choice = self._vulkan_missing_choice(
            gpu.VULKAN_MISSING_VR_TEXT if vr else self.cfg.vulkan_missing_warning(),
            not vr and bool(self.cfg.vulkan_fix()))
        if choice == "d3d12":
            self.play.intel_driver.apply()
        elif choice == "play":
            self._vulkan_play_anyway = True
        return not choice

    def _vulkan_recheck_done(self, devices):
        probe, self._vulkan_recheck = self._vulkan_recheck, None
        if probe is None:   # the window was asked to close meanwhile
            return
        probe.deleteLater()
        self._vulkan_result(devices)
        self.play.clear_message()
        self._vulkan_rechecked = True
        self.start_game(stale_ok=True)
        self._vulkan_rechecked = False   # also when the start stopped before it asked

    def _vulkan_missing_choice(self, text, offer) -> str:
        """'d3d12', 'play' or '' (Cancel, closed)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Vulkan is missing")
        box.setText(text)
        use = box.addButton("Use Direct3D 12", QMessageBox.AcceptRole) if offer else None
        anyway = box.addButton("Play anyway", QMessageBox.DestructiveRole)
        cancel = box.addButton("Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(use or cancel)
        box.exec()
        clicked = box.clickedButton()
        return "play" if clicked is anyway else "d3d12" if use is not None and clicked is use else ""

    def _vulkan_result(self, devices):
        if devices and self.cfg.detect_vulkan(devices):
            try:
                self.cfg.save()
            except OSError:
                pass
        self.refresh_intel_driver_notices()

    def refresh_intel_driver_notices(self):
        """The notice of an old Intel Vulkan driver (#672) or a missing Vulkan (#1282) on Play and Setup and next to
        Graphics API, and the Intel preset's texts on Settings (#1065)."""
        self.play.intel_driver.refresh()
        self.setup.intel_driver.refresh()
        self.play.prebuild.refresh(self.play.prebuild.install)   # not on a driver the notice warns about
        self.setup._refresh_prebuild(self.setup.busy())
        self.settings.refresh_intel_vulkan_texts()

    def refresh_all(self):
        self.play.refresh()
        self.about.refresh()
        install, _ = game.find_game(self.cfg)
        self.version.setText(f"Launcher {__version__}\nGame: {game.game_version(install)}")
        self.write_toml()

    def show_control_settings(self):
        self.settings.show_tab("Controls")
        self.show_page(2)

    def _graphics_warning(self, message):
        """A launcher change that could not reach the in-game graphics file, said in the status line whichever page
        saved it; "" once a write went in, which clears the line if it still shows that warning."""
        if message:
            self._shown_graphics_warning = message
            self.status(message, True)
        elif getattr(self, "_shown_graphics_warning", "") and self.footer.text() == self._shown_graphics_warning:
            self._shown_graphics_warning = ""
            self.status("")

    def _show_taken_in(self, keys, notes=()):
        """A save took a Save of the in-game Graphics screen in (a held pair the start runs again: the Graphics API
        back to Vulkan), or looked at the file at once (a Save it found): the rows it took in show it, forza.toml and
        Play follow; a Save it only held gets its rows' "In game:" lines; and the status line says what that look
        said (`notes`: [text, error]), as the window's own look does."""
        if keys:
            self.settings.show_taken_in(keys)
            self.write_toml()
            self.play.refresh()
        else:
            self.settings.refresh_in_game_lines()   # a Save held in the file: its rows' "In game:" notes
        lines = [text for text, _error in notes if text]
        error = any(error for _text, error in notes)
        if keys and not any(text.startswith("Applied") for text in lines):
            lines.insert(0, "Applied the graphics settings saved in the game's pause menu.")
        text = " ".join(dict.fromkeys(lines))
        if not text:
            return
        warning = getattr(self, "_shown_graphics_warning", "")
        if warning and self.footer.text() == warning:   # a change of that save still waits: the line keeps saying so
            self._shown_graphics_warning = f"{text} {warning}"
            self.status(self._shown_graphics_warning, True)
        else:
            self.status(text, error)

    def _show_merged(self, keys):
        """A save found a newer launcher.json of another window and took its settings over: their rows show them, so no
        row shows a value the next start does not run. No line: the window they were set in said what there was."""
        self.settings.show_taken_in(keys)
        self.play.refresh()

    def status(self, text, error=False):
        self.footer.setText(text)
        self.footer.setVisible(bool(text))
        self.footer.setStyleSheet(f"color: {theme.ERR if error else theme.MUTED};")

    def set_busy(self, busy):
        self._busy = busy

    def radio_busy(self):
        return hasattr(self, "radio") and self.radio.busy()

    def lock_radio_navigation(self, locked):
        # Keeps folder changes, installs and other publishers out of a radio build.
        self._radio_locked = locked
        for button in self.navs.buttons():
            button.setEnabled(not locked or button is self.nav_button(RADIO_PAGE_ID))
        self._apply_radio_lock()

    def _apply_radio_lock(self):
        locked = getattr(self, "_radio_locked", False)
        for i in range(self.subnav.count()):
            self.subnav.setTabEnabled(i, not locked or self.subnav.tabData(i) == RADIO_PAGE_ID)

    def closeEvent(self, e):
        if getattr(self, "_vulkan_recheck", None) is not None:   # Play waits for it: no game starts now
            self._vulkan_recheck = None
            self.play.clear_message()
        # Cancel before another task can defer closing. The thread may already have
        # stopped with its finished signal still waiting to resume Play.
        if getattr(self, "_dlss_task", None) is not None:
            self._close_after_dlss = True
            self._dlss_task.cancel()
            self.status("Cancelling the DLSS download…")
            e.ignore()
            return
        if self.about.steam is not None and self.about.steam.busy():
            self.status("Finishing the Steam shortcut before closing. Keep Steam closed…")
            QTimer.singleShot(100, self.close)
            e.ignore()
            return
        if self.radio_busy():
            self._close_after_radio = True
            self.radio.cancel()
            self.status("Stopping the radio build before closing…")
            e.ignore()
            return
        if self.catalogs.busy():
            self.catalogs.closing = True
            self.catalogs.cancel_task()
            self.status("Stopping the catalog operation before closing…")
            e.ignore()
            return
        if not self.saves.shutdown():
            e.ignore()
            return
        if self.about.updates.busy():
            if self.about.updates.installing:
                self.status("Installing the update. The launcher will restart when it's ready…")
                e.ignore()
                return
            self.about.updates.closing = True
            self.about.updates.cancel_task()
            self.status("Stopping the update request before closing…")
            e.ignore()
            return
        if self.setup.busy():
            if QMessageBox.question(self, "Quit", "A task is still running. Stop it and quit? "
                                    "A build resumes where it stopped.") != QMessageBox.Yes:
                e.ignore()
                return
            self.setup.task.cancel()
            self.setup.task.wait(15000)
        if self.texture_packs.busy():
            what = ("Make HD pack is still running. Stop it and quit? It continues where it stopped next time."
                    if self.texture_packs.hd_busy() else
                    "A texture pack is being compressed. Stop it and quit? What is compressed stays.")
            if QMessageBox.question(self, "Quit", what) != QMessageBox.Yes:
                e.ignore()
                return
            self.texture_packs.shutdown()
        if not self.gallery.shutdown():
            self._close_after_gallery = True
            self.status("Finishing photo tasks before closing…")
            e.ignore()
            return
        if self.running():
            self._close_after_game = True
            self.stop_game()
            self.status("Waiting for the game to close…")
            e.ignore()
            return
        # Installation flushed settings before handing off. Avoid writing the old config
        # over migrations made by a newly started Flatpak launcher.
        service = getattr(self.session, 'haptics', None)
        if service and service.running:
            service.stop()
            self.status('Releasing adaptive triggers…')
            QTimer.singleShot(50, self.close)
            e.ignore()
            return
        if not self.about.updates.restarting:
            self.settings.flush()
        self.cleanup_update_downloads()
        super().closeEvent(e)

    def _gallery_idle(self):
        if self._close_after_gallery:
            QTimer.singleShot(0, self.close)

    # ---- first run ---------------------------------------------------------------------
    def _first_run(self):
        """Apply installer privacy choices after import, then offer presets on first launch."""
        new = not self.cfg.loaded
        applied = online_features.take_installer_choice(self.cfg, new)
        if new:
            self.cfg.d["new_profile"] = False     # only the welcome is still pending
            # A new profile's one-time steps (forza.toml's import, the card's preset) are where its values start, not
            # changes of the in-game rows: nothing goes into the in-game file for them (#1092). A file this data
            # folder already holds (launcher.json deleted, another data folder chosen) is what the game runs at
            # every start, so it is taken in again over them; the status line says so once.
            from .. import ingame
            self.cfg.d["graphics_rows"] = ingame.first_record(self.cfg)
            self.cfg.d["last_graphics_import"] = ""
            self.cfg.ingame_import_notice = ""
            # also without a file: the look records that there is none, so the first change may create it
            ingame.import_pending(self.cfg, log=lambda t: self.cfg.add_import_notice(t),
                                  on_error=lambda m: setattr(self.cfg, "ingame_import_error", m))
        if new or applied:
            # These pages were created before the installer choice was applied.
            self.settings.rebuild()
            self.about.updates.automatic.setChecked(bool(self.cfg.d["check_updates"]))
            try:
                self.cfg.save()
            except OSError:
                pass
        return online_features.welcome_pending(self.cfg)

    # ---- forza.toml ---------------------------------------------------------------------
    def write_toml(self):
        install, _ = game.find_game(self.cfg)
        if install is None:
            return
        try:
            from ..config import write_toml
            write_toml(self.cfg, install.dir / "forza.toml")
        except OSError as e:
            self.status(f"Could not write forza.toml in {install.dir}: {e}", True)

    def preview_text(self):
        install, looked = game.find_game(self.cfg)
        if install is None:
            return render_toml(self.cfg) + "\n# (the game is not built yet)"
        try:
            plan = game.build_plan(self.cfg, install, write=False)
        except Exception as e:
            return render_toml(self.cfg) + f"\n# {e}"
        lines = [f"# {plan.toml_path}", plan.toml_text.rstrip(), "", "# environment"]
        lines += [f"{k}={v}" for k, v in sorted(plan.env.items()) if k != "LD_LIBRARY_PATH"]
        lines += [f"unset {k}" for k in plan.unset]
        lines += ["", "# command", plan.command_line()]
        if plan.server_argv:
            lines += ["", "# local server", " ".join(plan.server_argv)]
        return "\n".join(lines)

    def reset_settings(self):
        if QMessageBox.question(self, "Reset settings", "Reset every setting on the Settings page to its default?") \
                != QMessageBox.Yes:
            return
        # An in-game Save not taken in yet is older than this reset: take it in first, so it cannot bring its
        # values back at the next Play (#1092).
        self.settings._take_ingame_graphics()
        from .. import config, schema, specs
        # The new settings are made on a dict of their own and go in at the end in one step: the shader prebuild
        # can plan from the live settings on its worker thread meanwhile, and must never see bare defaults (#1187).
        # The view shares the rest of the config: the steps' changes to gpu, online and advanced are the live ones.
        settings = {**schema.defaults(), **config.FIRST_RUN}
        new = self.cfg.with_settings(settings)
        new.apply_preset(new.gpu_vendor())
        new.apply_intel_vulkan_default()   # Direct3D 12 where a new launcher.json gets it (#1065)
        settings.update(specs.recommended(new.pc_specs(), settings, new.gpu_vendor()))
        # Leave cfg.online (the Servers page's choice: Offline, Local, Custom, Public) alone (#1091).
        self.cfg.d["profile"] = {"mode": "own", "xenia_content": "", "xenia_xuid": ""}
        for k in ("extra_args", "extra_env", "extras_toml"):
            self.cfg.advanced[k] = ""
        new.apply_integrated_default()   # Scene anti-aliasing Off as the card's button sets it (#640)
        online_features.keep_off_after_reset(new)
        self.cfg.d["settings"] = settings   # a new dict, as before: the page is rebuilt from it
        self.cfg.graphics_reset = True      # every in-game row too, also one at the same value (#1092)
        self.settings.rebuild()
        self.settings.flush()

    # ---- playing -----------------------------------------------------------------------
    def running(self):
        return self.session is not None and self.session.poll() is None

    def play_in_vr(self):
        """Play in VR: the first time, the checklist; then a start with the VR values."""
        if not self.cfg.d["vr"].get("checklist_hidden"):
            dialog = VrChecklist(self)
            if not dialog.exec():
                return
            if dialog.dont_show.isChecked():
                self.cfg.d["vr"]["checklist_hidden"] = True
                try:
                    self.cfg.save()
                except OSError:
                    pass
        self.start_game(True)

    def carry_failure_choice(self, root, reason) -> str:
        """Asks what to do about saves that were not copied into the data folder of its own: 'retry',
        'new' (start a new career there) or 'quit'."""
        box = QMessageBox(self)
        box.setWindowTitle("Your saves were not copied")
        box.setText(literal(f"Your saves were not copied into this copy's data folder {root}: {reason}."))
        from .. import datafolder
        box.setInformativeText("If the game starts now, it starts a new career in that folder. Your saves are "
                               "still in their old folder, unchanged. " + datafolder.new_career_means(root))
        retry = box.addButton("Retry the copy", QMessageBox.AcceptRole)
        new = box.addButton("Start a new career here", QMessageBox.DestructiveRole)
        box.addButton("Quit", QMessageBox.RejectRole)
        box.exec()
        return "retry" if box.clickedButton() is retry else "new" if box.clickedButton() is new else "quit"

    def take_kept_title_update(self, named: str):
        """After a carry-over ran in this open window (Retry): its settings were loaded before, so the Title Update 4
        that carry-over named in P's launcher.json (`named`, from the copy itself: never read back from the file,
        which a save of this window during the copy may have written over) is taken when they name none, saved
        (which also puts it back in the file) and shown in Setup and Play. Nothing else is taken. A save of this
        window during the copy may have taken it already (Config.save keeps what another launcher wrote, #1062):
        then it is only shown."""
        current = str(self.cfg["tu_package"] or "").strip()
        if not named or (current and os.path.normcase(os.path.abspath(current))
                         != os.path.normcase(os.path.abspath(named))):
            return
        if not current:
            self.cfg["tu_package"] = named
            try:
                self.cfg.save()
            except OSError:
                pass
        setup = getattr(self, "setup", None)
        if setup is not None and hasattr(setup, "tu"):
            setup.tu.setText(self.cfg["tu_package"])
            setup.refresh()
        play = getattr(self, "play", None)
        if play is not None:
            play.refresh()

    def carry_failure_cleared(self) -> bool:
        """True when Play may start: no copy of the saves failed into the data folder of its own, or the
        player retried it with success or chose a new career there. Quit closes the launcher."""
        from .. import datafolder
        if not self.cfg.portable():
            return True
        root = self.cfg.data_home()
        reason = datafolder.carry_failure(root)
        if not reason:
            return True
        choice = self.carry_failure_choice(root, reason)
        if choice == "new":
            datafolder.carry_new_career(root)
            return True
        if choice == "retry":
            try:
                text, named = carry_over(QApplication.instance(), parent=self)
            except datafolder.CarryBusy as busy:
                self.play.show_message(str(busy), True)
                return False
            self.take_kept_title_update(named)     # also when the saves still failed or the copy raised later
            reason = datafolder.carry_failure(root)
            if reason:
                self.play.show_message(f"Your saves were still not copied: {reason}. Details: {paths.launcher_log()}",
                                       True, keep=True)
                return False
            if text:
                self.play.show_message(text)
            return True
        QTimer.singleShot(0, self.close)
        return False

    def _start_running(self) -> bool:
        """The game, its preparation (Vulkan, DLSS, saves), the last crash report or a Setup task runs: no second
        start."""
        return bool(self.running() or self._dlss_task is not None or self._vulkan_recheck is not None
                    or self._crash_probe is not None or self.saves.busy() or self._busy)

    def start_blocked(self) -> bool:
        """start_game would refuse for now, and so must Play's Prebuild shaders note: it starts the game too."""
        return self._start_running() or self.radio.busy() or self.catalogs.busy()

    def start_game(self, vr=None, stale_ok=False):
        unreadable = datafolder.folder_blocker(self.cfg)  # Windows (#1040): the game would stop at once; before
        if unreadable:                                    # any question (a new career is final for that folder)
            self.play.show_message(unreadable, True)
            return
        if not self.carry_failure_cleared():
            return
        if self.radio.busy():
            self.play.show_message("Wait for the radio build to finish before starting the game.", True)
            return
        if self.catalogs.busy():
            self.play.show_message('Wait for the catalog operation to finish before starting the game.', True)
            return
        if self._start_running():
            return
        if vr is not None:   # the DLSS download and the Vulkan check start the game again without asking: keep the
            self._vr_start = vr   # choice, and not that of a press refused above while they run
        install, looked = game.find_game(self.cfg)
        if install is None:
            self.play.show_message(game.missing_message(looked), True)
            return
        old_game = datafolder.play_blocker(self.cfg, install)   # Windows (#1040): a game built before it asked for
        if old_game:                                            # the UTF-8 code page, in a folder that needs it
            self.play.show_message(old_game, True)
            return
        too_old = builder.cpu_blocker(self.cfg.data_home(), install.dir)
        if too_old:
            self.play.show_message(too_old, True)
            return
        ok, msg = __import__("forza_launcher.installer", fromlist=["x"]).check_game_folder(self.cfg.game_files())
        if not ok:
            self.play.show_message(msg, True)
            return
        # Windows without the Microsoft C++ runtime (a copy Setup did not install): placed next to the game from
        # the player's Visual Studio, else this message instead of Windows' error box. One that only looks too
        # old: a question. Installed (or Wine): nothing happens.
        runtime, why = vcruntime.play_state(install.dir, lambda t: self.status(t))
        if runtime == vcruntime.ABSENT:
            self.play.show_message(why, True)
            return
        if runtime == vcruntime.DOUBTFUL and not self._runtime_play_anyway:
            if not self._runtime_choice(why):
                paths.log_error("Microsoft Visual C++ runtime: " + why + " The player chose Cancel.")
                return
            paths.log_error("Microsoft Visual C++ runtime: " + why + " The player chose Play anyway.")
            self._runtime_play_anyway = True
        if not stale_ok and game.outside_build(self.cfg) is None:
            old = builder.stale_build(self.cfg.data_home(), self.cfg["tu_package"])
            if old:
                choice = self._stale_build_choice(old)
                if choice == "build":
                    self.show_page(1)
                if choice != "play":
                    return
        self.settings.flush()
        self._import_ingame_graphics()
        if self._vulkan_blocks_start(getattr(self, "_vr_start", False)):
            return
        preparation = (self.cfg.data_home(), install.dir, self.cfg.settings.get("fh1_upscaler"))
        if (dlss.enabled(self.cfg) or dlss.menu_runtime_enabled(self.cfg)) and self._dlss_prepared != preparation:
            self._prepare_dlss(install.dir)
            return
        self._dlss_prepared = None
        vr_record = copy.deepcopy(self.cfg.d["vr"].get("applied"))
        power_record = copy.deepcopy(self.cfg.d["power"].get("applied"))
        try:
            plan = game.build_plan(self.cfg, install, write=True, import_graphics=False,
                                   log=lambda t: self.status(t),
                                   vr=getattr(self, "_vr_start", False))
        except (RuntimeError, OSError) as e:
            self._start_failed(e)
            return
        self._start_records_before = (plan, vr_record, power_record)
        self.saves.before_launch(plan, lambda: self._start_plan(plan), failed=lambda _m: self._start_not_run(plan))

    def _start_not_run(self, plan):
        """A start whose game never ran (the save backup cancelled or failed, the game not starting, #1092): the
        records build_plan saved for it (VR's, Battery saver's and Play's fallbacks) go back to what they were, so a
        later Save from a game started without the launcher keeps 72 fps or 30 fps, the player's choice. Not
        forget_start_values: an older record still waiting for its Save stays as it was."""
        before, self._start_records_before = getattr(self, "_start_records_before", None), None
        if before is None or before[0] is not plan:
            return
        changed = False
        for kind, record in (("vr", before[1]), ("power", before[2])):
            if self.cfg.d[kind].get("applied") != record:
                self.cfg.d[kind]["applied"] = record
                changed = True
        if changed:
            try:
                self.cfg.save()
            except OSError as e:
                self.status(f"Could not save launcher settings: {e}", True)

    _runtime_play_anyway = False    # "Play anyway" to the runtime question, for this launcher run

    def _runtime_choice(self, text) -> bool:
        """The Microsoft C++ runtime looks too old or could not be read: True for Play anyway."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Microsoft Visual C++ runtime")
        box.setText(text)
        box.setInformativeText("The game can crash at start with an older runtime. If it runs on this PC, "
                               "press Play anyway.")
        anyway = box.addButton("Play anyway", QMessageBox.AcceptRole)
        cancel = box.addButton("Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is anyway

    def _stale_build_choice(self, detail):
        """Play with a game built by an older launcher: 'build' (go to Setup), 'play' or '' (closed)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("The game needs a rebuild")
        box.setText("The game was built with an older version, and needs a rebuild.")
        box.setInformativeText(detail + "\n\nPress Build now to go to Setup > Build. Playing the old build can "
                               "crash, especially on content you imported with this launcher (FM4 tracks and cars).")
        build = box.addButton("Build now", QMessageBox.AcceptRole)
        anyway = box.addButton("Play anyway", QMessageBox.DestructiveRole)
        box.setDefaultButton(build)
        box.exec()
        clicked = box.clickedButton()
        return "build" if clicked is build else "play" if clicked is anyway else ""

    def _start_failed(self, error):
        if str(error) != self._last_start_error:
            self._last_start_error = str(error)
            paths.log_error("start the game", error)
        self.play.warn.setTextFormat(Qt.PlainText)
        self.play.show_message(errors.message(error, "start the game", paths.launcher_log()), True, keep=True)

    def _start_plan(self, plan):
        try:
            context = crash_report.launch_context(self.cfg, plan)
            session = game.Session(plan)
            session.start()
        except (RuntimeError, OSError, ValueError) as e:
            self._start_not_run(plan)
            self._start_failed(e)
            return
        self._start_records_before = None
        self._last_start_error = None
        self.session = session
        self.session_plan = plan
        self._session_started = time.time()  # co-op results earned now belong to this save
        self._report_context = context
        self._crash_report = None
        self.play.crash_report.hide()
        self._dlss_session_status = None
        self._shader_warmup_status = None
        self.play.set_shader_warmup(None)
        self.play.clear_message()
        if plan.notes:   # what the player set up but the game will not find (TU4, DLC): keep it in view
            self.play.show_message("The game is running. " + " ".join(plan.notes), True, keep=True)
        else:
            self.play.show_message("The game is running.")
        self.poll.start()
        self.play.refresh()

    def _prepare_dlss(self, renderer_folder=None):
        from .workers import Task
        from types import SimpleNamespace
        from ..installer import InstallError
        from ..fetch import Cancelled

        # Settings remain editable while the worker runs. Pin this download to
        # the data folder selected when Play was pressed.
        home = self.cfg.data_home()
        vendor = self.cfg.gpu_vendor()
        # prepare() checks the graphics card too (#107): pin it with the folder.
        download_cfg = SimpleNamespace(data_home=lambda: home, gpu_vendor=lambda: vendor)

        preparation = (home, renderer_folder, self.cfg.settings.get("fh1_upscaler"))

        def run(task):
            try:
                if renderer_folder is not None:
                    dlss.check_renderer(renderer_folder)
                dlss.prepare(download_cfg,
                             lambda done, total: task.progress.emit(done / total if total else 0,
                                                                   "Downloading NVIDIA DLSS"),
                             task.cancelled)
                if task.cancelled():
                    raise Cancelled()
            except (OSError, RuntimeError) as error:
                raise InstallError(str(error)) from error
            return "NVIDIA DLSS is ready."

        task = Task(run, "set up NVIDIA DLSS")
        self._dlss_task = task
        self._dlss_preparing = preparation
        self._dlss_result = (False, "DLSS setup did not finish.")
        self.play.play.setEnabled(False)
        self.play.show_message("Checking NVIDIA DLSS. First use downloads about 56 MB.")
        task.progress.connect(lambda fraction, _detail: self.status(
            f"Downloading NVIDIA DLSS… {fraction:.0%}"))
        task.done.connect(self._dlss_download_done)
        task.finished.connect(self._dlss_download_finished)
        task.start()
        self.play.refresh()

    def _dlss_download_done(self, ok, message):
        self._dlss_result = (ok, message)

    def _dlss_download_finished(self):
        task, self._dlss_task = self._dlss_task, None
        # Cancel can arrive after the worker reported success or an ordinary failure.
        cancelled = task.cancelled()
        task.deleteLater()
        self.play.play.setEnabled(True)
        self.play.refresh()
        if self._close_after_dlss:
            self._close_after_dlss = False
            self._dlss_prepared = None
            self.close()
            return
        if cancelled:
            self._dlss_prepared = None
            self.status("Launch cancelled.")
            self.play.show_message("Launch cancelled.")
            return
        ok, message = self._dlss_result
        self.status(message, not ok)
        if ok:
            self._dlss_prepared = self._dlss_preparing
            self.start_game(stale_ok=True)
        else:
            if not dlss.enabled(self.cfg) and dlss.menu_runtime_enabled(self.cfg):
                # DLSS is optional in a native session. A failed download must
                # not prevent playing offline with native rendering.
                self._dlss_prepared = self._dlss_preparing
                self.start_game(stale_ok=True)
                self.play.show_message(f"Native rendering is available. Could not set up NVIDIA DLSS: {message}",
                                       True, keep=True)
            else:
                self._dlss_prepared = None
                self.play.show_message(f"Could not set up NVIDIA DLSS: {message}", True, keep=True)

    def stop_game(self):
        if self.saves.busy():
            self.saves.cancel()
            return
        if self._dlss_task is not None:
            self._dlss_task.cancel()
            self.status("Cancelling the DLSS download…")
            return
        if self.session is not None:
            self.session.stop()

    def _show_coop_notes(self):
        """When the co-op results thread is done: what it added to the career, and the results
        that wait (an event this career has not unlocked), under the Play page's last message."""
        if self._coop_thread is not None and self._coop_thread.is_alive():
            return
        self._coop_timer.stop()
        self._coop_thread = None
        notes, self._coop_notes = self._coop_notes, []
        if notes and self.session is None:
            current = self.play.msg.text()
            self.play.show_message("\n".join(([current] if current else []) + notes))

    def update_haptics(self, settings):
        if self.session:
            self.session.update_haptics(settings)

    def _import_ingame_graphics(self, refresh=True):
        """Read pending in-game Graphics changes, refresh the Settings page, and surface any error (#1092).
        refresh=False: the caller changes settings next and refreshes the page itself."""
        from .. import ingame
        problems, lines = [], []
        before = dict(self.cfg.settings)
        applied = ingame.import_pending(self.cfg, log=lines.append, on_error=problems.append)
        if applied:
            if refresh:   # in place: the player may be typing in another row
                self.settings.show_taken_in([k for k, v in self.cfg.settings.items() if k not in before or before[k] != v])
            self.write_toml()
        elif refresh:
            self.settings.refresh_in_game_lines()   # a Save held in the file: its rows' "In game:" notes
        error = problems[-1] if problems else ""
        text = " ".join(dict.fromkeys(line for line in lines if line))   # every line of that look, in order
        if text or error:
            self.status(text or error, bool(error))
        return applied, error

    def _poll(self):
        if self.session is None:
            self.poll.stop()
            return
        code = self.session.poll()
        if code is None:
            monitor = getattr(self.session, "shader_warmup", None)
            warmup = monitor.poll() if monitor is not None else None
            if warmup != self._shader_warmup_status:
                self._shader_warmup_status = warmup
                self.play.set_shader_warmup(warmup)
            status = dlss.session_status(self.session_plan)
            if status and status != self._dlss_session_status:
                self._dlss_session_status = status
                error, message = status
                self.play.show_message(message, error, keep=error)
            return
        if code == game.RELAUNCH_EXIT_CODE and not self._close_after_game:
            try:
                if self.session.relaunch():
                    return
            except (OSError, ValueError) as e:
                paths.log_error("start the game again", e)
        self.poll.stop()
        stopped = getattr(self.session, "stop_requested", False) is True
        self.session.cleanup()
        self.session = None
        # a session on an imported FM4 circuit (#648) sends nothing: its shaders are FM4's
        fm4_circuit = bool(getattr(self.session_plan, "fm4_track", ""))
        try:  # shader lists from play (#276): in the background, silent, never holds up Play
            if not fm4_circuit:
                shader_share.share_in_background(self.cfg, self.session_plan)
        except Exception as e:
            paths.log_error("start the shader list upload", e)
        try:  # co-op campaign results (#309): the player's own festival event results to its save
            if not fm4_circuit:
                profile = getattr(self.session_plan, "save_profile", None)
                coop_grant.record_session(self.cfg, profile, getattr(self, "_session_started", 0),
                                          time.time())
                notes = self._coop_notes = []
                self._coop_thread = coop_grant.after_session_in_background(
                    self.cfg, profile, lambda line: (print(line), notes.append(line)))
                if self._coop_thread is not None:
                    self._coop_timer.start()
        except Exception as e:
            paths.log_error("start applying co-op results", e)
        self.play.challenges.refresh(force=True)  # the session's results are on the server now
        self._shader_warmup_status = None
        self.play.set_shader_warmup(None)
        plan = self.session_plan
        self.play.clear_message()
        if plan is not None:
            self.cfg.last_vulkan_play = None
            if code == 0 and not stopped:
                try:
                    self.cfg.last_vulkan_play = shader_prebuild.vulkan_play(plan)
                except Exception as e:
                    paths.log_error("read the Vulkan device used by Play", e)
        import_error = ""
        try:
            _, import_error = self._import_ingame_graphics()
        except Exception as e:
            paths.log_error("import in-game graphics settings", e)
        try:   # its Save is taken in: forget what the start set for itself, Battery saver's and VR's (#1092)
            ingame.forget_start_values(self.cfg, log=lambda t: self.status(t))
        except Exception as e:
            paths.log_error("forget the start's own values", e)
        if not game.exit_is_crash(plan, code, stopped):
            if import_error:
                self.play.show_message(import_error, True, keep=True)
            else:
                self.play.show_message("The game closed.")
        else:
            self.play.show_message(game.crash_reason(plan, code), True, keep=True)
            if game.vulkan_load_failed(plan):   # the game knows better than the probe (#1282)
                from .. import gpu
                gpu.set_vulkan_missing(True)
                self._vulkan_play_anyway = False
                self.refresh_intel_driver_notices()
            if code != game.CPU_EXIT_CODE:
                self._prepare_crash_report(plan, code)
        self.play.refresh()

        if self._close_after_game:
            self.close()

    def _prepare_crash_report(self, plan, code):
        from .workers import Probe
        context = self._report_context or crash_report.launch_context(self.cfg, plan)
        probe = Probe(lambda: crash_report.collect(plan, code, context), "read crash report", self)
        self._crash_probe = probe
        probe.result.connect(self._crash_report_ready)
        probe.start()

    def _crash_report_ready(self, report):
        probe, self._crash_probe = self._crash_probe, None
        if probe is not None:
            probe.deleteLater()
        self._crash_report = report
        self.play.crash_report.setVisible(report is not None)
        if report is None:
            self.status(f"Could not prepare the crash report. Details: {paths.launcher_log()}", True)
        self.play.refresh()

    def review_crash_report(self):
        if self._crash_report is None:
            return
        if self._crash_dialog is not None:
            self._crash_dialog.raise_()
            self._crash_dialog.activateWindow()
            return
        from .crash_report import CrashReportDialog
        dialog = CrashReportDialog(self._crash_report, self)
        self._crash_dialog = dialog
        dialog.finished.connect(self._crash_report_closed)
        dialog.open()

    def _crash_report_closed(self, _result):
        dialog, self._crash_dialog = self._crash_dialog, None
        if dialog is not None:
            self._crash_report = crash_report.CrashReport(dialog.title.text(), dialog.body.toPlainText(),
                                                        dialog.report.log_path)
            dialog.deleteLater()


def carry_over(app, parent=None) -> tuple:
    """With a data folder of its own (paths.portable_root) that has not had it yet: the one-time copy of the
    saves, settings, Title Update 4, DLC and extracted game from the usual folders
    (datafolder.carry_to_portable), with a small window while it runs (modal for `parent`, the open window on
    Retry). Returns (the line for the Play page, '' when nothing was copied; the Title Update 4 the copy named
    in P's launcher.json, or '', also when a later step of the copy raised). Raises datafolder.CarryBusy when
    another launcher is copying into the same folder; anything else that fails is logged, and a copy of the
    saves that failed is kept in the state (datafolder.carry_failure: Play asks first) and tried again at the
    next start."""
    from .. import datafolder
    root = paths.portable_root()
    if root is None or not datafolder.carry_due(root):
        return "", ""
    from PySide6.QtWidgets import QProgressDialog
    state = {"text": "", "result": None, "busy": None, "named": ""}

    def work():
        try:
            from .. import installer
            check = installer.check_game_folder
        except Exception as exc:     # the game files cannot be checked: they are not carried
            paths.log_error("data folder: the game files cannot be checked", exc)
            check = lambda folder: (False, "the game files cannot be checked")   # noqa: E731
        try:
            state["result"] = datafolder.carry_to_portable(
                root, log=lambda text: paths.log_error("data folder: " + text),
                progress=lambda text: state.__setitem__("text", text), check_game=check,
                on_named=lambda named: state.__setitem__("named", named))
        except datafolder.CarryBusy as exc:
            state["busy"] = exc
        except Exception as exc:
            paths.log_error("data folder: the carry-over stopped", exc)

    box = QProgressDialog(f"Bringing your saves and settings into {root}…", "", 0, 0, parent)
    if parent is not None:             # the open window takes no input while the copy runs
        box.setWindowModality(Qt.WindowModal)
    box.setWindowTitle(APP_NAME)
    box.setCancelButton(None)
    box.setMinimumDuration(0)
    thread = threading.Thread(target=work, name="carry-over", daemon=True)
    thread.start()
    box.show()
    shown = ""
    while thread.is_alive():
        app.processEvents()
        if state["text"] != shown:
            shown = state["text"]
            box.setLabelText(f"{shown} into {root}…")
        thread.join(0.05)
    box.close()
    box.deleteLater()
    if state["busy"] is not None:
        raise state["busy"]
    result = state["result"]
    if result is None:                 # also when it raised after naming the Title Update 4: still handed back
        return "", state["named"]
    text = result.message(root)
    if result.problems:
        text = f"{text} Not copied: {'; '.join(result.problems)}. Details: {paths.launcher_log()}".strip()
    if result.failed:
        text += " Play asks what to do before the game starts a new career in this folder."
    return text, state["named"]


def data_folder_unusable(root) -> str:
    """'' when the data folder of its own `root` can be used; else the message that names it and what chose
    it (the launcher then closes instead of starting as a new copy with default settings)."""
    from .. import datafolder
    chars = datafolder.unbuildable_chars(root)     # Windows (#1040): as --prepare's exit 5, before anything is
    if chars:                                      # copied into it or written there (the probe writes)
        return (f"This copy of the launcher keeps its settings and saves in {datafolder.shown_path(root)} "
                f"({datafolder.portable_reason()}), "
                f"but its path has characters that the build tools and the game cannot read on this PC: {chars}. "
                f"{datafolder.reason_words(chars)}"
                f"To use another folder, {datafolder.own_folder_fix(plain=True)}, then start the launcher again. "
                "The launcher closes now, so that nothing is copied or written there.")
    why = datafolder.portable_problem(root)
    if not why:
        return ""
    return (f"This copy of the launcher keeps its settings and saves in {root} ({datafolder.portable_reason()}), "
            f"but {why}. Is its drive connected? Connect it, or make the folder writable, then start the launcher "
            "again. The launcher closes now, so that it does not start as a new copy with default settings.")


def run(argv):
    cleanenv.restore_process_environment()   # programs Qt starts (xdg-open) must not inherit _internal
    from PySide6.QtCore import Qt as _Qt
    QApplication.setHighDpiScaleFactorRoundingPolicy(_Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    # Qt WebEngine (the website sign-in window, ui/web_view.py) is imported only when that window
    # opens, which Qt allows only with shared OpenGL contexts, set before the QApplication.
    QApplication.setAttribute(_Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication([sys.argv[0]] + argv)
    browser.install()   # links Qt opens itself take the same clean way (#815)
    app.setApplicationName("forza-reimagined-launcher")
    app.setDesktopFileName(paths.FLATPAK_ID or "forza-reimagined")
    theme.load_fonts()
    theme.apply_palette(app)
    app.setStyleSheet(theme.stylesheet())

    def report(exc_type, exc, tb):
        """Any exception that reaches the top (a slot, a thread): log it and say so, never vanish."""
        exc.__traceback__ = tb
        log = paths.log_error(f"unhandled {exc_type.__name__}", exc)
        if threading.current_thread() is not threading.main_thread():
            return   # a dialog must come from the GUI thread; the task wrappers report their own failures
        try:
            QMessageBox.critical(None, "Unexpected error", literal(f"{exc_type.__name__}: {exc}\n\nDetails: {log}"))
        except Exception:
            pass
    sys.excepthook = report
    threading.excepthook = lambda a: report(a.exc_type, a.exc_value, a.exc_traceback)
    root = paths.portable_root()
    if root is not None:
        unusable = data_folder_unusable(root)
        if unusable:
            # Not logged: the log is P/config/launcher.log, and writing it would make P again, so the next
            # start would pass this check and set up a new copy with default settings. The message says it all.
            QMessageBox.critical(None, APP_NAME, unusable)
            return 1
    from .. import datafolder
    try:
        carried, _named = carry_over(app)    # (the settings are loaded below, after the copy)
    except datafolder.CarryBusy as busy:
        QMessageBox.information(None, APP_NAME, str(busy))
        return 1
    cfg = Config()
    if carried:
        cfg.notices.append(carried)
    # Qt file dialogs participate in controller navigation. In Flatpak they also keep
    # the real paths needed for a Games on Demand package and its adjacent .data folder.
    # The system's open only where the player asked for them (Settings > Advanced, #884).
    file_dialogs.apply(cfg)
    try:
        win = MainWindow(cfg)
    except FirstRunImportError as exc:
        QMessageBox.critical(None, APP_NAME, literal(str(exc)))
        return 1
    from .gamepad import Navigation
    navigation = Navigation(win)
    app.aboutToQuit.connect(navigation.close)
    win.show()
    win.play.play.setFocus()
    QTimer.singleShot(0, navigation.start)
    return app.exec()
