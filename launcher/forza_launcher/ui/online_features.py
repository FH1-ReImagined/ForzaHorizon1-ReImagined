"""Edit the settings applied by the Classic and ReImagined launcher presets."""
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QGridLayout, QGroupBox, QHBoxLayout, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from .. import PRIVACY_URL, browser, online_features, schema, updater
from .widgets import Hero, label


PRIVACY_TEXT = "Public play sends your gamertag, player ID and IP address to Forza Live."
UPDATES_TEXT = "Updates contact GitHub."
DISCORD_TEXT = "Discord activity uses the Discord app."

GAMEPLAY = ("fast_travel_anywhere", "reimagined_loading_tips")
SERVICES = ("share_shader_list", "coop_results", "challenges", "discord_presence")
WELCOME_TITLE = "Welcome to Forza Horizon 1: ReImagined"


class PlayPresetDialog(QDialog):
    def __init__(self, cfg, parent=None, *, onboarding=False):
        super().__init__(parent)
        self.onboarding = onboarding
        self.setWindowTitle("Choose how to play" if onboarding else "Play preset")
        outer = QVBoxLayout(self)
        self.editor = QWidget()
        outer.addWidget(self.editor)
        lay = QVBoxLayout(self.editor)
        lay.setContentsMargins(0, 0, 0, 0)
        from_installer = onboarding and bool(online_features.state(cfg)["installer"])
        if from_installer:
            lay.addWidget(label("Your Windows installer choice is already applied."))
        save_text = "Continue" if onboarding else "Save settings"
        lay.addWidget(label(f"Choosing a preset replaces the settings below. Select {save_text} to save your changes."))
        choices = QGridLayout()
        choices.setColumnStretch(0, 1)
        choices.setColumnStretch(1, 1)
        self.presets = {}
        for name, online in (("Classic", False), ("ReImagined", True)):
            button = QRadioButton(name)
            # Keep both buttons in the tab chain. The resulting settings determine which is checked.
            button.setAutoExclusive(False)
            button.clicked.connect(self.choose)
            self.presets[online] = button
            choices.addWidget(button, 0, int(online))
        choices.addWidget(label("Plays offline, turns off Fast Travel Anywhere, and restores the original loading tips.",
                                "help"), 1, 0)
        choices.addWidget(label("Plays on the Public server with Fast Travel Anywhere and ReImagined loading tips.",
                                "help"), 1, 1)
        self.custom = label("Custom settings", "muted")
        lay.addLayout(choices)
        lay.addWidget(self.custom)
        self.server = QComboBox()
        self.server.setAccessibleName("Server")
        for mode, title in (("offline", "Offline"), ("public", "Public server"),
                            ("local", "This PC"), ("custom", "Custom server")):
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
        # A copy RecompLauncher manages never checks for updates itself (updater.managed): the choice is not
        # offered, the presets leave it as it is, and nothing says that this copy contacts GitHub.
        self.managed = updater.managed()
        self.updates = QCheckBox("Check for launcher updates")
        self.updates.setChecked(bool(cfg.d["check_updates"]))
        lay.addWidget(self.updates)
        if self.managed:
            self.updates.hide()
        lay.addWidget(label(" ".join([PRIVACY_TEXT] + ([] if self.managed else [UPDATES_TEXT]) + [DISCORD_TEXT]),
                            "help"))
        policy = QPushButton("Read the privacy policy")
        policy.setObjectName("link")
        policy.clicked.connect(lambda: browser.open_url(QUrl(PRIVACY_URL)))
        lay.addWidget(policy)
        buttons = QDialogButtonBox()
        self.save_button = buttons.addButton(save_text, QDialogButtonBox.AcceptRole)
        self.save_button.setObjectName("primary")
        self.save_button.setDefault(True)
        if onboarding:
            buttons.addButton("Back", QDialogButtonBox.RejectRole)
        else:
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
            self.next_step.clicked.connect(self.show_presets)

        self.server.currentIndexChanged.connect(self.refresh_selection)
        for check in (*self.checks.values(), self.updates):
            check.toggled.connect(self.refresh_selection)
        self.refresh_selection()
        if from_installer:
            self.show_presets()
        elif onboarding:
            self.show_welcome()

    def show_welcome(self):
        self.editor.hide()
        self.welcome.show()
        self.setWindowTitle(WELCOME_TITLE)
        self.next_step.setDefault(True)
        self.next_step.setFocus()
        self.adjustSize()

    def show_presets(self):
        self.welcome.hide()
        self.editor.show()
        self.setWindowTitle("Choose how to play")
        self.save_button.setDefault(True)
        focus = next((button for button in self.presets.values() if button.isChecked()), self.save_button)
        focus.setFocus()
        self.adjustSize()

    def reject(self):
        if not self.onboarding:
            super().reject()
        elif not self.editor.isHidden():
            self.show_welcome()

    def refresh_selection(self):
        server = self.server.currentData()
        values = [c.isChecked() for c in self.checks.values()] + ([] if self.managed else [self.updates.isChecked()])
        classic = server == "offline" and not any(values)
        reimagined = server == "public" and all(values)
        self.presets[False].setChecked(classic)
        self.presets[True].setChecked(reimagined)
        self.custom.setVisible(not (classic or reimagined))

    def choose(self):
        enabled = self.sender() is self.presets[True]
        self.server.setCurrentIndex(self.server.findData("public" if enabled else "offline"))
        for check in self.checks.values():
            check.setChecked(enabled)
        if not self.managed:
            self.updates.setChecked(enabled)
        self.refresh_selection()

    def apply(self, cfg):
        mode = self.server.currentData()
        if cfg.online["mode"] != mode:
            online_features.state(cfg)["on"] = mode != "offline"
        cfg.online["mode"] = mode
        for key, check in self.checks.items():
            cfg.settings[key] = check.isChecked()
        if not self.managed:
            cfg.d["check_updates"] = self.updates.isChecked()
        online_features.state(cfg)["ask"] = False
