"""Text from mods, packs and other files is shown as written: a name like "<b>Big</b>" stays those
characters in labels, tooltips and message boxes, never formatting, a picture or a link.

`shown` and `outside_text_problems` are for other pages' tests too: load a page with data holding
OUTSIDE (or your own markers), then `self.assertEqual(outside_text_problems(page), [])`."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401

from forza_launcher import mods, server_list, texture_compress, texture_packs  # noqa: E402
from forza_launcher.config import Config  # noqa: E402

try:
    from PySide6.QtCore import QCoreApplication, QEvent, QModelIndex, Qt
    from PySide6.QtGui import QTextDocument
    from PySide6 import QtGui
    from PySide6.QtWidgets import QAbstractItemView, QApplication, QLabel, QMessageBox, QWidget
except ImportError:
    QApplication = None

from test_mods import make_mod  # noqa: E402
from test_texture_packs import FP, make_pack, png  # noqa: E402

# Bits of HTML in the four fields of a manifest; each must be shown as these very characters.
NAME = "<b>Big</b> mod"
VERSION = '<img src="file:///tmp/evil.png">1.0'
AUTHOR = "Tom &amp; Co"
DESCRIPTION = '<a href="https://example.invalid/">Click here</a> to fix your game.\nSecond line'
# A folder name can hold neither "/" nor, on Windows, "<" and ">".
FOLDER = "Evil &amp; Co" if os.name == "nt" else "<i>Evil &amp; <img src=evil.png>"
PACK_FOLDER = "Evil &amp; Co"   # a pack's folder name cannot hold < or > (texture_packs._valid_folder_name)
OUTSIDE = (NAME, VERSION, AUTHOR, '<a href="https://example.invalid/">', FOLDER, PACK_FOLDER)   # (not in the launcher's own words)


def manifest(name=NAME, version=VERSION, author=AUTHOR, description=DESCRIPTION):
    q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'  # noqa: E731
    return f"name = {q(name)}\nversion = {q(version)}\nauthor = {q(author)}\ndescription = {q(description)}\n"


def shown(text, fmt=None) -> str:
    """The characters a QLabel (of text format `fmt`), a tooltip or a message box shows for `text`
    (tooltips and message boxes are AutoText): rich text is read as Qt reads it."""
    fmt = Qt.AutoText if fmt is None else fmt
    if fmt == Qt.PlainText or (fmt == Qt.AutoText and not QtGui.Qt.mightBeRichText(text)):
        return text
    doc = QTextDocument()
    doc.setHtml(text)
    return doc.toPlainText()


def _item_tips(view):
    """[(where, tooltip)] of every cell of an item view's model (item widgets and model views alike;
    a tree's children too)."""
    model, where = view.model(), f"{view.objectName() or type(view).__name__} item"
    if model is None:
        return []
    tips, parents = [], [QModelIndex()]
    while parents:
        parent = parents.pop()
        for r in range(model.rowCount(parent)):
            for c in range(model.columnCount(parent)):
                index = model.index(r, c, parent)
                tip = index.data(Qt.ToolTipRole)
                if tip:
                    tips.append((where, str(tip)))
                if c == 0 and model.rowCount(index) > 0:
                    parents.append(index)
    return tips


def _texts(root):
    """[(where, text, text format)] of every label and tooltip under `root` (item tooltips too)."""
    texts = []
    for w in [root] + root.findChildren(QWidget):
        name = w.objectName() or type(w).__name__
        if isinstance(w, QLabel):
            texts.append((f"label {name}", w.text(), w.textFormat()))
        if w.toolTip():
            texts.append((f"tooltip of {name}", w.toolTip(), Qt.AutoText))
        if isinstance(w, QAbstractItemView):
            texts += [(where, tip, Qt.AutoText) for where, tip in _item_tips(w)]
    return texts


def outside_text_problems(root, markers=OUTSIDE) -> list:
    """Every label and tooltip under `root` (item tooltips of lists, tables and models too) whose
    text holds one of `markers` that it would not show as written: [] when all of them do."""
    problems = []
    for where, text, fmt in _texts(root):
        lost = [m for m in markers if m in text and m not in shown(text, fmt)]
        if lost:
            problems.append(f"{where}: {text!r} does not show {lost}")
    return problems


def outside_texts(root, markers=OUTSIDE) -> int:
    """How many labels and tooltips under `root` hold a marker, as written or escaped (so that a
    check that finds no problem has looked at something)."""
    return sum(1 for _, text, fmt in _texts(root) if any(m in text or m in shown(text, fmt) for m in markers))


class Questions:
    """QMessageBox.question's texts, answered No (or Yes)."""
    def __init__(self, answer=None):
        self.texts, self.answer = [], answer

    def __call__(self, _parent, title, text, *args, **kwargs):
        self.texts.append((title, text))
        return QMessageBox.Yes if self.answer else QMessageBox.No


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class Literal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_plain_text_is_left_as_it_is(self):
        from forza_launcher.ui.widgets import literal
        for text in ("Sunset Roads 1.2 by Sam & Kim", "Two lines\nthe second < 3 > 1", "", "a\n<b>after the first line</b>"):
            self.assertEqual(literal(text), text)

    def test_text_that_looks_like_html_shows_as_written(self):
        from forza_launcher.ui.widgets import literal
        for text in (NAME, VERSION, AUTHOR, DESCRIPTION, FOLDER, "Tom &lt;3", "  <b>x</b>  two  spaces\n\nend\n"):
            self.assertEqual(shown(literal(text)), text, text)
            self.assertNotEqual(literal(text), text) if QtGui.Qt.mightBeRichText(text) else None

    def test_windows_line_ends_make_one_line_break_each(self):
        from forza_launcher.ui.widgets import literal

        def label_height(text, fmt):
            lb = QLabel()
            lb.setTextFormat(fmt)
            lb.setText(text)
            return lb.sizeHint().height()

        def box_height(text, fmt):
            box = QMessageBox()
            self.addCleanup(box.deleteLater)
            box.setTextFormat(fmt)
            box.setText(text)
            return box.findChild(QLabel, "qt_msgbox_label").sizeHint().height()

        def same_lines(rich, plain):   # rich and plain lines may round to heights a pixel apart (Windows' font)
            self.assertAlmostEqual(rich, plain, delta=QLabel().fontMetrics().height() // 2)

        three = "<b>x</b> one\r\ntwo\r\nthree"
        same_lines(label_height(literal(three), Qt.AutoText), label_height(three, Qt.PlainText))
        same_lines(box_height(literal(three), Qt.AutoText), box_height(three, Qt.PlainText))
        self.assertEqual(label_height(literal(three), Qt.AutoText), label_height(literal(three.replace("\r\n", "\n")), Qt.AutoText))
        self.assertEqual(shown(literal(three)), three.replace("\r\n", "\n"))
        lone = "<b>x</b> one\rtwo\rthree"   # a lone CR: three lines, as a message box shows it plain
        same_lines(box_height(literal(lone), Qt.AutoText), box_height(lone, Qt.PlainText))

    def test_the_label_helper_is_plain_and_link_labels_stay_rich(self):
        from forza_launcher.ui.mods_page import GUIDE_LINK, _link_label
        from forza_launcher.ui.widgets import label
        self.assertEqual(label(NAME).textFormat(), Qt.PlainText)
        link = _link_label(f"Read {GUIDE_LINK}.")
        self.assertEqual(link.textFormat(), Qt.RichText)
        self.assertTrue(link.openExternalLinks())
        self.assertEqual(shown(link.text(), link.textFormat()), "Read the mod guide.")


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class ModsPageText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from forza_launcher.ui.mods_page import ModsPage
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.cfg = Config(self.t / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.t / "home")
        self.dir = mods.mods_dir(self.cfg)
        self.dir.mkdir(parents=True)
        make_mod(self.dir, "Plain", 'name = "Sunset Roads"\nversion = "1.2"\nauthor = "Sam & Kim"\n'
                                    'description = "Smoother roads.\\nAnd signs."\n')
        self.page = ModsPage(self.cfg, window=None)

    def tearDown(self):
        self.page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def add_hostile(self, folder=FOLDER, text=manifest()):
        make_mod(self.t / "downloads", folder, text)
        self.assertTrue(self.page.add_path(self.t / "downloads" / folder))
        return self.page._current()

    def test_names_fields_and_folder_show_as_written(self):
        m = self.add_hostile()
        self.assertEqual((m.title, m.version, m.author, m.description, m.folder),
                         (NAME, VERSION, AUTHOR, DESCRIPTION, FOLDER))
        summary = f"{NAME} {VERSION} by {AUTHOR}"
        self.assertEqual(shown(self.page.message.text(), self.page.message.textFormat()),
                         f"Added {summary} (1 file(s)).")
        row = self.page.table.currentRow()
        self.assertEqual([self.page.table.item(row, c).text() for c in range(3)], [NAME, VERSION, AUTHOR])
        self.assertEqual(shown(self.page.table.item(row, 0).toolTip()), DESCRIPTION)
        details = shown(self.page.details.text(), self.page.details.textFormat())
        self.assertEqual(details.splitlines()[:4], [summary] + DESCRIPTION.splitlines() + [f"Folder: {FOLDER}"])

    def test_a_folder_name_without_a_manifest_shows_as_written(self):
        m = self.add_hostile(text="")
        self.assertEqual(m.title, FOLDER)
        row = self.page.table.currentRow()
        self.assertEqual(shown(self.page.table.item(row, 0).toolTip()), FOLDER)
        self.assertEqual(shown(self.page.message.text(), self.page.message.textFormat()), f"Added {FOLDER} (1 file(s)).")

    def test_the_remove_and_replace_questions_show_the_name_as_written(self):
        self.add_hostile()
        ask = Questions()
        with patch.object(QMessageBox, "question", ask):
            self.page.remove_selected()
            self.page.add_path(self.t / "downloads" / FOLDER)
        (t1, remove), (t2, replace) = ask.texts
        self.assertEqual(t1, "Remove mod")
        self.assertEqual(shown(remove), f'Remove "{NAME}"? Its folder {FOLDER} is deleted from the mods folder.')
        self.assertEqual(t2, "Replace mod")
        self.assertEqual(shown(replace), f'A mod named "{FOLDER}" is there already. Replace it with this one?')
        self.assertEqual(shown(self.page.message.text(), self.page.message.textFormat()),
                         f'"{FOLDER}" was not added: "{FOLDER}" is kept.')

    def test_no_label_or_tooltip_of_the_page_shows_markup_from_a_mod(self):
        self.add_hostile()
        for r in range(self.page.table.rowCount()):   # each row's details in turn
            self.page.table.selectRow(r)
            self.assertGreater(outside_texts(self.page), 0)
            self.assertEqual(outside_text_problems(self.page), [])

    @unittest.skipIf(os.name == "nt", "a Windows folder name cannot hold < or >")
    def test_the_data_folder_in_the_empty_page_shows_as_written_and_the_link_stays(self):
        from forza_launcher.ui.mods_page import ModsPage
        self.cfg.advanced["data_root"] = str(self.t / "<b>home</b> &amp;")
        page = ModsPage(self.cfg, window=None)
        self.addCleanup(page.deleteLater)
        text = page.empty.text()
        self.assertEqual(page.empty.textFormat(), Qt.RichText)
        self.assertIn(f"put a mod folder in {mods.mods_dir(self.cfg)}. ", shown(text, Qt.RichText))
        self.assertIn('<a href="', text)
        self.assertIn("<b>Add mod…</b>", text)

    def test_normal_text_is_unchanged(self):
        self.page.table.selectRow(0)
        self.assertEqual(self.page.details.textFormat(), Qt.PlainText)
        self.assertEqual(self.page.details.text().splitlines()[:4],
                         ["Sunset Roads 1.2 by Sam & Kim", "Smoother roads.", "And signs.", "Folder: Plain"])
        self.assertEqual(self.page.table.item(0, 0).toolTip(), "Smoother roads.\nAnd signs.")
        ask = Questions()
        with patch.object(QMessageBox, "question", ask):
            self.page.remove_selected()
        self.assertEqual(ask.texts, [("Remove mod", 'Remove "Sunset Roads"? Its folder Plain is deleted from the mods folder.')])


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class TexturePacksPageText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from forza_launcher.ui.texture_packs_page import TexturePacksPage
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.cfg = Config(self.t / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.t / "home")
        self.dir = texture_packs.textures_dir(self.cfg)
        make_pack(self.dir, "Rocks", {f"{FP[0]}.png": png()}, 'name = "Rocks HD"\nauthor = "Sam & Kim"\n')
        for p in (patch.object(texture_compress, "available", return_value=True),):
            p.start()
            self.addCleanup(p.stop)
        self.page = TexturePacksPage(self.cfg, window=None)

    def tearDown(self):
        self.page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_a_pack_shows_its_fields_and_folder_as_written(self):
        self.page.compress_added.setChecked(False)
        if os.name != "nt":   # a folder name the game cannot use: refused, and named as written
            make_pack(self.t / "downloads", FOLDER, {f"{FP[1]}.png": png()}, manifest())
            self.assertFalse(self.page.add_path(self.t / "downloads" / FOLDER))
            self.assertTrue(shown(self.page.message.text(), self.page.message.textFormat())
                            .startswith(f'Not added: "{FOLDER}" cannot be a texture pack\'s folder name'))
        make_pack(self.t / "downloads", PACK_FOLDER, {f"{FP[1]}.png": png()}, manifest())
        self.assertTrue(self.page.add_path(self.t / "downloads" / PACK_FOLDER), self.page.message.text())
        p = self.page._current()
        self.assertEqual((p.title, p.version, p.author, p.description, p.folder),
                         (NAME, VERSION, AUTHOR, DESCRIPTION, PACK_FOLDER))
        summary = f"{NAME} {VERSION} by {AUTHOR}"
        self.assertTrue(shown(self.page.message.text(), self.page.message.textFormat())
                        .startswith(f"Added {summary} (1 texture(s))."))
        row = self.page.table.currentRow()
        self.assertEqual(self.page.table.item(row, 0).text(), NAME)
        self.assertEqual(shown(self.page.table.item(row, 0).toolTip()), DESCRIPTION)
        details = shown(self.page.details.text(), self.page.details.textFormat())
        self.assertEqual(details.splitlines()[:3], [summary] + DESCRIPTION.splitlines())
        self.assertIn(f"Folder: {PACK_FOLDER}", details.splitlines())
        self.assertGreater(outside_texts(self.page), 0)
        self.assertEqual(outside_text_problems(self.page), [])
        ask = Questions()
        with patch.object(QMessageBox, "question", ask):
            self.page.compress_pack(p)
            self.page.remove_selected()
        (t1, compress), (t2, remove) = ask.texts
        self.assertTrue(shown(compress).startswith(f'Compress the 1 PNG texture(s) of "{NAME}"? '))
        self.assertEqual(shown(remove), f'Remove "{NAME}"? Its folder {PACK_FOLDER} is deleted from the textures folder.')

    @unittest.skipIf(os.name == "nt", "a Windows folder name cannot hold < or >")
    def test_the_textures_folder_in_the_empty_page_shows_as_written(self):
        from forza_launcher.ui.texture_packs_page import TexturePacksPage
        self.cfg.advanced["data_root"] = str(self.t / "<b>home</b>")
        page = TexturePacksPage(self.cfg, window=None)
        self.addCleanup(page.deleteLater)
        self.assertIn(f"put a pack folder in {texture_packs.textures_dir(self.cfg)}, ", shown(page.empty.text(), Qt.RichText))

    def test_normal_text_is_unchanged(self):
        self.page.table.selectRow(0)
        self.assertEqual(self.page.details.textFormat(), Qt.PlainText)
        self.assertEqual(self.page.details.text().splitlines()[0], "Rocks HD by Sam & Kim")
        self.assertEqual(self.page.table.item(0, 0).toolTip(), "Rocks")


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class OtherPlaces(unittest.TestCase):
    """Server list entries, songs, saves' backups, device names, the window's status line."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.cfg = Config(self.t / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.t / "home")

    def test_a_listed_server_shows_its_address_and_contact_as_written(self):
        from forza_launcher.ui.servers_page import ServersPage
        page = ServersPage(self.cfg, None, fetch=lambda: [], ping_all=lambda addresses: {})
        self.addCleanup(page.deleteLater)
        page.listed = server_list.parse_servers([{"name": "<b>Fast</b> EU", "address": "<b>x<i>.example:21200",
                                                  "contact": '<a href="https://example.invalid/">me</a>'}])
        page.fill()
        row = [s.address for s in page.rows].index("<b>x<i>.example:21200")
        page.table.selectRow(row)
        self.assertEqual(shown(page.table.item(row, 0).toolTip()), "<b>x<i>.example:21200")
        self.assertEqual(outside_text_problems(page), [])

    def test_a_song_file_name_shows_as_written(self):
        from forza_launcher.ui.radio_page import RadioPage
        page = RadioPage(self.cfg, SimpleNamespace(running=lambda: False))
        self.addCleanup(page.deleteLater)
        page._add(["/music/<b>Loud</b> &amp; clear.flac"])
        self.assertEqual(shown(page.songs.item(0).toolTip()), "/music/<b>Loud</b> &amp; clear.flac")

    def test_a_binding_row_shows_device_names_as_written(self):
        from forza_launcher.ui.bindings_editor import BindingRow
        row = BindingRow(SimpleNamespace(label="<b>Throttle</b>"), lambda r: None, lambda r: None, lambda r: None)
        self.addCleanup(row.deleteLater)
        row.show_value("Axis 2 on <b>Wheel</b> &amp; pedals")
        self.assertEqual(outside_text_problems(row, ("<b>Throttle</b>", "<b>Wheel</b> &amp;")), [])
        self.assertEqual(row.value.text(), "Axis 2 on <b>Wheel</b> &amp; pedals")

    def test_a_backup_named_like_html_shows_as_written(self):
        from forza_launcher.ui import saves_page
        ask = Questions()
        snap = SimpleNamespace(label="<b>Before</b> &amp; after")
        page = SimpleNamespace(restore_button=SimpleNamespace(isEnabled=lambda: True),
                               table=SimpleNamespace(currentRow=lambda: 0), entries=[snap],
                               profile=SimpleNamespace(label="<i>Sam</i>"))
        with patch.object(QMessageBox, "question", ask):
            saves_page.SavesPage.restore_selected(page)
        self.assertEqual(shown(ask.texts[0][1]), "Restore “<b>Before</b> &amp; after” to <i>Sam</i>?\n\n"
                                                 "Your current save will be backed up before it is replaced.")


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class StartBoxes(unittest.TestCase):
    """The boxes window.run() shows itself: the settings import error and the unexpected error."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def start(self, game_dir):
        """window.run() up to the first window, whose import of the game's forza.toml (in `game_dir`,
        invalid) fails: [(title, text)] of the critical boxes."""
        import threading
        from forza_launcher.ui import window
        hooks = sys.excepthook, threading.excepthook
        self.addCleanup(lambda: (setattr(sys, "excepthook", hooks[0]), setattr(threading, "excepthook", hooks[1])))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        game = root / game_dir
        game.mkdir()
        (game / "forza.toml").write_text("[graphics\n", encoding="utf-8")
        boxes = []
        install = SimpleNamespace(dir=game, exe=game / "forza")
        with patch.object(window, "QApplication"), \
                patch.object(window.cleanenv, "restore_process_environment"), \
                patch.object(window.browser, "install"), \
                patch.object(window.paths, "portable_root", return_value=None), \
                patch.object(window, "carry_over", return_value=("", [])), \
                patch.object(window, "Config", lambda: Config(root / "launcher.json")), \
                patch.object(window.file_dialogs, "apply"), \
                patch.object(window.game, "find_game", return_value=(install, [])), \
                patch.object(window, "MainWindow", side_effect=lambda cfg: window._import_game_settings(cfg)), \
                patch.object(window.QMessageBox, "critical", lambda _parent, title, text: boxes.append((title, text))):
            self.assertEqual(window.run([]), 1)
        return game, boxes

    # A Windows folder name cannot hold < or >, but "&lt;" also makes Qt read text as rich text.
    ODD = "&lt;b&gt;game" if os.name == "nt" else "<b>game"

    def test_the_settings_import_error_names_the_file_as_written(self):
        game, boxes = self.start(self.ODD)
        self.assertEqual(len(boxes), 1)
        self.assertTrue(shown(boxes[0][1]).startswith(f"Could not import game settings from {game / 'forza.toml'}.\n\n"))

    def test_the_unexpected_error_box_shows_the_error_as_written(self):
        from forza_launcher.ui import window
        self.start("game")
        boxes = []
        error = OSError(f"Could not read {self.ODD}.zip: <img src=x.png>")
        with patch.object(window.paths, "log_error", return_value="launcher.log"), \
                patch.object(window.QMessageBox, "critical", lambda _parent, title, text: boxes.append((title, text))):
            sys.excepthook(OSError, error, None)
        self.assertEqual(boxes, [("Unexpected error", boxes[0][1])])
        self.assertEqual(shown(boxes[0][1]), f"OSError: {error}\n\nDetails: launcher.log")


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class WindowTexts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_status_line_boxes_and_settings_show_outside_text_as_written(self):
        from forza_launcher import build_env, vr
        from forza_launcher.ui import window as window_module
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cfg = Config(root / "launcher.json")
        cfg.loaded = True
        cfg.advanced["data_root"] = str(root)
        cfg.gpu.update(checked=True, vendor="nvidia")
        cfg.d["check_updates"] = False
        # an odd mod and pack installed, for the walk over the whole window at the end
        make_mod(mods.mods_dir(cfg), FOLDER, manifest())
        make_pack(texture_packs.textures_dir(cfg), PACK_FOLDER, {f"{FP[1]}.png": png()}, manifest())
        with patch("forza_launcher.paths.config_dir", return_value=root), \
                patch("forza_launcher.game.find_game", return_value=(None, [])), \
                patch("forza_launcher.build_env._detect_tools", return_value=build_env.Tools()):
            win = window_module.MainWindow(cfg)
            try:
                win.status("Not added: <b>pack</b>.zip holds <img src=x.png> &amp; more", True)
                self.assertEqual(win.footer.textFormat(), Qt.PlainText)
                self.assertEqual(win.footer.text(), "Not added: <b>pack</b>.zip holds <img src=x.png> &amp; more")
                # Install DLC: the names of damaged packages, in Setup and in the warning
                page = win.setup
                page.task = Mock(blocked=False, busy=False, unbuildable=False, warning=True)
                page.task.isRunning.return_value = False
                page._bar, page._cancel_btn, page._msg = page.bar2, None, page.msg2
                message = "Installed 2 DLC package(s). Damaged: <b>Rally</b> &amp; <i>Pack</i> (bad hash)."
                with patch.object(QMessageBox, "warning") as warning:
                    page._finished(True, message)
                self.assertEqual(warning.call_args.args[1], "Damaged DLC")
                self.assertEqual(shown(warning.call_args.args[2]), message)
                # Saves not copied into a portable copy: the system's words name the files
                reason = "[Errno 13] Permission denied: 'content/<b>Pack</b> &amp; co'"
                seen = []
                with patch.object(QMessageBox, "exec", lambda box: seen.append(box.text())):
                    win.carry_failure_choice(root, reason)
                self.assertEqual(shown(seen[0]), f"Your saves were not copied into this copy's data folder {root}: {reason}.")
                # Settings > Servers: Play uses a listed server's address
                cfg.online["mode"], cfg.online["custom_server"] = "custom", "<b>x<i>.example:21200"
                win.settings._show_server()
                self.assertEqual(win.settings.server_status.textFormat(), Qt.PlainText)
                self.assertEqual(win.settings.server_status.text(), "Play uses: Your server: <b>x<i>.example:21200")
                # Build: a title update whose zip holds no valid package names the file inside it
                win.setup.ms = None
                with patch("forza_launcher.installer.check_game_folder", return_value=(True, "")), \
                        patch("forza_launcher.installer.inspect_title_update",
                              return_value=(False, "Could not read <b>tu</b>.bin: bad magic")), \
                        patch.object(QMessageBox, "warning") as warning:
                    cfg["tu_package"] = "tu.zip"
                    win.setup._build()
                self.assertEqual(warning.call_args.args[1], "Title update")
                self.assertTrue(shown(warning.call_args.args[2]).startswith("Could not read <b>tu</b>.bin: bad magic\n\n"))
                # Settings > VR: the name in the OpenXR runtime's manifest, in a label with links
                with patch("forza_launcher.vr.detect", return_value=vr.Runtime("<b>Odd</b> &amp; XR", "/x.json")):
                    win.settings.rebuild()
                self.assertEqual(win.settings.vr_status.textFormat(), Qt.RichText)
                self.assertEqual(shown(win.settings.vr_status.text(), Qt.RichText), "\u2713 <b>Odd</b> &amp; XR found")
                # The whole window (Setup, Play, Settings and every other page) with the odd mod and pack
                # selected and a listed server chosen: no label or tooltip shows their text as markup
                server = {"name": "<b>Fast</b> EU", "address": "<b>x<i>.example:21200",
                          "contact": '<a href="https://example.invalid/">me</a>'}
                win.servers.listed = server_list.parse_servers([server])
                server_list.choose(cfg, server["address"])
                win.servers.fill()
                win.settings._show_server()
                win.refresh_all()
                for page in (win.mods, win.texture_packs):
                    page.refresh()
                    page.table.selectRow([i for i, m in enumerate(page.items) if m.title == NAME][0])
                markers = OUTSIDE + (server["name"], server["address"], server["contact"])
                self.assertGreater(outside_texts(win, markers), 5)
                self.assertEqual(outside_text_problems(win, markers), [])
            finally:
                until = time.monotonic() + 4
                while getattr(win.setup, "_probes", None) and time.monotonic() < until:
                    self.app.processEvents()
                    time.sleep(0.01)
                win.close()
                win.deleteLater()
                self.app.processEvents()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == "__main__":
    unittest.main()
