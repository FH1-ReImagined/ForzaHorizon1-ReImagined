"""Edit the settings applied by the Classic and ReImagined launcher presets."""
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QGridLayout, QGroupBox, QHBoxLayout, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from .. import PRIVACY_URL, browser, online_features, schema
from .widgets import Hero, label


GAMEPLAY = ("fast_travel_anywhere", "reimagined_loading_tips", "radio_keep_in_events")
SERVICES = ("live_signin", "share_shader_list", "coop_results", "challenges", "discord_presence")


class PlayPresetDialog(QDialog):
    def __init__(self, cfg, parent=None, *, onboarding=False):
        super().__init__(parent)
        self.setWindowTitle("Choose how to play" if onboarding else "Play preset")
        outer = QVBoxLayout(self)
        self.editor = QWidget()
        outer.addWidget(self.editor)
        lay = QVBoxLayout(self.editor)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(label("Choose a starting point, then adjust the settings below."))
        choices = QHBoxLayout()
        self.presets = {}
        group = QButtonGroup(self)
        group.setExclusive(False)
        group.idClicked.connect(self.choose)
        for name, online in (("Classic", False), ("ReImagined", True)):
            button = QRadioButton(name)
            button.setAutoExclusive(False)
            self.presets[online] = button
            group.addButton(button, int(online))
            choices.addWidget(button)
        self.custom = label("Custom settings", "muted")
        choices.addWidget(self.custom)
        lay.addLayout(choices)
        lay.addWidget(label("Classic starts offline with the original travel, radio and loading tips. ReImagined enables "
                            "public online play and the extras below.", "help"))
        self.server = QComboBox()
        self.server.setAccessibleName("Server")
        for mode, title in (("offline", "Offline"), ("public", "Public server"),
                            ("local", "Local server"), ("custom", "Custom server")):
            if mode != "custom" or cfg.online.get("custom_server") or cfg.online["mode"] == "custom":
                self.server.addItem(title, mode)
        self.server.setCurrentIndex(self.server.findData(cfg.online["mode"]))
        lay.addWidget(label("Server"))
        lay.addWidget(self.server)
        self.checks = {}
        for title, keys in (("Gameplay", GAMEPLAY), ("Online services", SERVICES)):
            group = QGroupBox(title)
            grid = QGridLayout(group)
            for i, key in enumerate(k for k in keys if schema.BY_KEY[k].applies()):
                setting = schema.BY_KEY[key]
                check = QCheckBox(setting.label)
                check.setToolTip(setting.help)
                check.setChecked(bool(cfg.settings[key]))
                grid.addWidget(check, i // 2, i % 2)
                self.checks[key] = check
            lay.addWidget(group)
        self.updates = QCheckBox("Check for launcher updates")
        self.updates.setChecked(bool(cfg.d["check_updates"]))
        lay.addWidget(self.updates)
        lay.addWidget(label("Public play sends your gamertag, player ID and IP address to Forza Live. "
                            "Updates contact GitHub. Discord activity uses the Discord app.", "help"))
        policy = QPushButton("Read the privacy policy")
        policy.setObjectName("link")
        policy.clicked.connect(lambda: browser.open_url(QUrl(PRIVACY_URL)))
        lay.addWidget(policy)
        buttons = QDialogButtonBox()
        save = buttons.addButton("Continue" if onboarding else "Save settings", QDialogButtonBox.AcceptRole)
        save.setObjectName("primary")
        save.setDefault(True)
        if not onboarding:
            buttons.addButton(QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        if onboarding:
            self.welcome = QWidget()
            outer.insertWidget(0, self.welcome)
            intro = QVBoxLayout(self.welcome)
            intro.setContentsMargins(8, 8, 8, 8)
            intro.setSpacing(14)
            intro.addWidget(Hero())
            intro.addWidget(label("Welcome to the Horizon Festival", "pageTitle"))
            intro.addWidget(label("Play the original Horizon offline, or head online with ReImagined. "
                                  "You can change your choice from the Play page anytime."))
            self.next_step = QPushButton("Choose how to play")
            self.next_step.setObjectName("primary")
            intro.addWidget(self.next_step)
            def show_presets():
                self.welcome.hide()
                self.editor.show()
                self.setWindowTitle("Choose how to play")
                save.setDefault(True)
                self.presets[not self.presets[False].isChecked()].setFocus()
                self.adjustSize()
            self.next_step.clicked.connect(show_presets)
            self.setWindowTitle("Welcome to Forza Horizon 1: ReImagined")
            self.editor.hide()
            save.setDefault(False)
            self.next_step.setDefault(True)
            self.next_step.setFocus()
            # Seed the new gameplay choices while retaining imported server and privacy preferences.
            enabled = cfg.online["mode"] != "offline" and online_features.state(cfg)["on"] is not False
            for key in self.checks.keys() & GAMEPLAY:
                self.checks[key].setChecked(enabled)
            if not enabled:
                self.checks["live_signin"].setChecked(False)

        self.server.currentIndexChanged.connect(self.refresh_selection)
        for check in (*self.checks.values(), self.updates):
            check.toggled.connect(self.refresh_selection)
        self.refresh_selection()

    def refresh_selection(self):
        server = self.server.currentData()
        values = [c.isChecked() for c in self.checks.values()] + [self.updates.isChecked()]
        classic = server == "offline" and not any(values)
        reimagined = server == "public" and all(values)
        self.presets[False].setChecked(classic)
        self.presets[True].setChecked(reimagined)
        self.custom.setVisible(not (classic or reimagined))

    def choose(self, enabled):
        enabled = bool(enabled)
        self.server.setCurrentIndex(self.server.findData("public" if enabled else "offline"))
        for check in self.checks.values():
            check.setChecked(enabled)
        self.updates.setChecked(enabled)
        self.refresh_selection()

    def apply(self, cfg):
        cfg.online["mode"] = self.server.currentData()
        for key, check in self.checks.items():
            cfg.settings[key] = check.isChecked()
        cfg.d["check_updates"] = self.updates.isChecked()
        online_features.state(cfg).update(on=cfg.online["mode"] != "offline", ask=False)
