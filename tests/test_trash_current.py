# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import date, timedelta
import os
import sys
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

import pytest

pytest.importorskip("dbus")
if sys.platform != "linux":
    pytest.skip("Trash shortcut requires Linux", allow_module_level=True)

from gi.repository import Gtk

from quodlibet import config
import trash_current
from quodlibet.formats import AudioFile
from quodlibet.qltk.delete import TrashDialog
from tests import TestCase, mkstemp, run_gtk_loop


class TTrashCurrent(TestCase):
    def setUp(self):
        config.init()
        self.song = AudioFile({"~filename": "/example/song.ogg"})
        self.app = SimpleNamespace(
            player=SimpleNamespace(song=self.song),
            window=Mock(),
            library=SimpleNamespace(librarian=Mock()),
        )
        self.app_patch = patch.object(trash_current, "app", self.app)
        self.app_patch.start()
        self.trash_patch = patch.object(trash_current, "trash_songs")
        self.trash_songs = self.trash_patch.start()
        self.service = trash_current.TrashCurrentService()

    def tearDown(self):
        self.service.close()
        self.trash_patch.stop()
        self.app_patch.stop()
        config.quit()

    def test_trashes_track_at_time_of_request(self):
        assert self.service.TrashCurrent()
        self.app.player.song = AudioFile({"~filename": "/example/next.ogg"})
        run_gtk_loop()
        self.app.window.present.assert_called_once_with()
        self.trash_songs.assert_called_once_with(
            self.app.window, [self.song], ANY
        )

    def test_no_current_track(self):
        self.app.player.song = None
        assert not self.service.TrashCurrent()
        run_gtk_loop()
        self.trash_songs.assert_not_called()

    def test_stream_is_not_trashed(self):
        self.app.player.song = Mock(is_file=False)
        assert not self.service.TrashCurrent()
        self.trash_songs.assert_not_called()

    def test_does_not_fall_back_to_permanent_deletion(self):
        config.set("settings", "bypass_trash", True)
        assert not self.service.TrashCurrent()
        self.trash_songs.assert_not_called()

    def test_rechecks_trash_setting_before_confirmation(self):
        assert self.service.TrashCurrent()
        config.set("settings", "bypass_trash", True)
        run_gtk_loop()
        self.trash_songs.assert_not_called()

    def test_repeated_shortcuts_do_not_open_multiple_dialogs(self):
        def confirm(*args):
            # The confirmation dialog runs a nested GTK loop.
            assert not self.service.TrashCurrent()

        self.trash_songs.side_effect = confirm
        assert self.service.TrashCurrent()
        assert not self.service.TrashCurrent()
        run_gtk_loop()
        self.trash_songs.assert_called_once()
        assert self.service.TrashCurrent()

    def test_disabling_plugin_cancels_pending_request(self):
        assert self.service.TrashCurrent()
        self.service.close()
        run_gtk_loop()
        self.trash_songs.assert_not_called()
        # The same bus name and object path can be registered on re-enable.
        self.service = trash_current.TrashCurrentService()

    def test_error_does_not_leave_shortcut_busy(self):
        self.trash_songs.side_effect = OSError("Trash unavailable")
        self.service._busy = True
        with self.assertRaises(OSError):
            self.service._confirm(self.song)
        assert self.service.TrashCurrent()

    def _confirm_file(self, response):
        fd, filename = mkstemp(suffix=".ogg")
        with os.fdopen(fd, "wb") as output:
            output.write(b"x" * 4096)
        self.app.player.song = AudioFile(
            {"~filename": filename, "~#filesize": 1, "~#length": 180.5}
        )
        self.app.window = Gtk.Window()
        try:
            self.trash_patch.stop()
            dialog = Mock()
            dialog.run.return_value = response
            with patch.object(TrashDialog, "for_songs", return_value=dialog):
                assert self.service.TrashCurrent()
                run_gtk_loop()
            return filename
        finally:
            self.app.window.destroy()

    def test_confirmation_removes_file_and_updates_library(self):
        filename = self._confirm_file(TrashDialog.RESPONSE_TRASH)
        assert not os.path.exists(filename)
        assert trash_current._totals.get() == (4096, 180.5)
        self.app.library.librarian.remove.assert_called_once_with(
            [self.app.player.song]
        )

    def test_cancel_keeps_file_and_library(self):
        filename = self._confirm_file(Gtk.ResponseType.CANCEL)
        assert os.path.exists(filename)
        assert trash_current._totals.get() == (0, 0)
        self.app.library.librarian.remove.assert_not_called()

    def test_totals_accumulate_for_successful_deletions(self):
        self._confirm_file(TrashDialog.RESPONSE_TRASH)
        self._confirm_file(TrashDialog.RESPONSE_TRASH)
        assert trash_current._totals.get() == (8192, 361)

    def test_failed_trash_does_not_increase_totals(self):
        with (
            patch.object(
                trash_current.trash, "trash",
                side_effect=trash_current.trash.TrashError("Trash unavailable"),
            ),
            patch("quodlibet.qltk.delete.ErrorMessage"),
        ):
            filename = self._confirm_file(TrashDialog.RESPONSE_TRASH)
        assert os.path.exists(filename)
        assert trash_current._totals.get() == (0, 0)
        self.app.library.librarian.remove.assert_not_called()

    def test_totals_update_open_preferences_after_deletion(self):
        with patch.object(trash_current, "KDEShortcut") as backend:
            backend.return_value.get.return_value = []
            prefs = trash_current.ShortcutPreferences()
        try:
            assert "0.0 MB" in prefs.totals_label.get_text()
            self._confirm_file(TrashDialog.RESPONSE_TRASH)
            assert prefs.totals_label.get_text() == trash_current._totals.text()
            assert "3.0 mins." in prefs.totals_label.get_text()
        finally:
            prefs.destroy()

    def test_missing_metadata_defaults_to_zero(self):
        def confirm(parent, songs, librarian):
            librarian.remove(songs)

        self.trash_songs.side_effect = confirm
        self.service._confirm(self.song)
        assert trash_current._totals.get() == (0, 0)
        self.app.library.librarian.remove.assert_called_once_with([self.song])


class TDeletionTotals(TestCase):
    def setUp(self):
        config.init()

    def tearDown(self):
        config.quit()

    def test_display_units(self):
        for size, seconds, expected in (
            (0, 0, "0.0 MB of storage amounting to 0.0 mins"),
            (250_000_000, 1800, "250.0 MB of storage amounting to 30.0 mins"),
            (1_000_000_000, 3600, "1.0 GB of storage amounting to 1.0 Hrs"),
            (1_500_000_000, 5400, "1.5 GB of storage amounting to 1.5 Hrs"),
            (1_000_000_000, 60, "1.0 GB of storage amounting to 1.0 mins"),
            (1_000_000, 3600, "1.0 MB of storage amounting to 1.0 Hrs"),
        ):
            with self.subTest(size=size, seconds=seconds):
                config.set("plugins", "trash_current_saved_bytes", size)
                config.set("plugins", "trash_current_saved_seconds", seconds)
                summary, message = trash_current._totals.text().split("\r\n\r\n")
                assert summary == "So far you've saved " + expected + "."
                assert message in trash_current._DAILY_MESSAGES

    def test_daily_message_stays_the_same_across_updates_and_restarts(self):
        with patch.object(trash_current, "date") as calendar:
            calendar.today.return_value = date(2026, 12, 31)
            message = trash_current._totals.text().split("\r\n\r\n")[-1]
            trash_current._totals.add(2_000_000, 90)
            assert trash_current._totals.text().endswith(message)
            assert trash_current.DeletionTotals().text().endswith(message)

    def test_daily_messages_cycle_across_year_boundary(self):
        messages = []
        cycle_length = len(trash_current._DAILY_MESSAGES)
        with patch.object(trash_current, "date") as calendar:
            for offset in range(cycle_length + 1):
                calendar.today.return_value = date(2026, 12, 28) + timedelta(
                    days=offset
                )
                messages.append(trash_current._totals.text().split("\r\n\r\n")[-1])
        assert len(set(messages[:cycle_length])) == cycle_length
        assert set(messages[:cycle_length]) == set(trash_current._DAILY_MESSAGES)
        assert messages[cycle_length] == messages[0]

    def test_totals_persist_and_continue_after_restart(self):
        fd, filename = mkstemp()
        os.close(fd)
        config.save(filename)
        config.init(filename)
        trash_current._totals.add(2_000_000, 90.5)
        config.quit()
        config.init(filename)
        restarted_totals = trash_current.DeletionTotals()
        assert restarted_totals.get() == (2_000_000, 90.5)
        restarted_totals.add(3_000_000, 120)
        assert restarted_totals.get() == (5_000_000, 210.5)


class TShortcutKeys(TestCase):
    def test_meta_shift_delete(self):
        key = trash_current.parse_shortcut("Meta+Shift+Delete")
        assert key == 0x13000007
        assert trash_current.format_shortcut(key) == "Meta+Shift+Delete"

    def test_aliases_and_case(self):
        assert trash_current.parse_shortcut(" super + shift + del ") == 0x13000007
        assert trash_current.parse_shortcut("control+alt+t") == 0x0C000054

    def test_function_and_printable_keys(self):
        for name in ("F1", "F12", "F35", "Space", "Plus", "PageDown", "7", "-"):
            with self.subTest(name=name):
                value = trash_current.parse_shortcut("Ctrl+" + name)
                assert trash_current.format_shortcut(value) == "Ctrl+" + name

    def test_unset(self):
        assert trash_current.parse_shortcut("  ") == 0
        assert trash_current.format_shortcut(0) == ""

    def test_invalid_input(self):
        for text in ("Meta", "Ctrl+", "Ctrl+Ctrl+T", "Hyper+T", "F36", "Delete+T"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                trash_current.parse_shortcut(text)


class TKDEShortcut(TestCase):
    def setUp(self):
        config.init()
        self.keys = [0x13000007]
        self.api = Mock()
        self.api.shortcut.side_effect = lambda action: list(self.keys)
        self.api.isGlobalShortcutAvailable.return_value = True

        def set_shortcut(action, keys, flags):
            if flags & 4:
                self.keys = list(keys)
            return list(self.keys)

        self.api.setShortcut.side_effect = set_shortcut
        self.interface_patch = patch.object(
            trash_current.dbus, "Interface", return_value=self.api
        )
        self.bus_patch = patch.object(trash_current.dbus, "SessionBus")
        self.install_patch = patch.object(trash_current.KDEShortcut, "_install_action")
        self.interface_patch.start()
        self.bus = self.bus_patch.start().return_value
        self.bus.name_has_owner.return_value = True
        self.install_patch.start()
        self.backend = trash_current.KDEShortcut()
        self.api.reset_mock()

    def tearDown(self):
        self.install_patch.stop()
        self.bus_patch.stop()
        self.interface_patch.stop()
        config.quit()

    def test_opening_preserves_existing_shortcut(self):
        trash_current.KDEShortcut()
        assert self.backend.get() == [0x13000007]
        assert self.api.setShortcut.call_args.args[2] == 2

    def test_conflict_keeps_previous_shortcut(self):
        self.api.isGlobalShortcutAvailable.return_value = False
        with self.assertRaises(ValueError):
            self.backend.set(0x0C000054)
        assert self.backend.get() == [0x13000007]
        self.api.setShortcut.assert_not_called()

    def test_save_and_clear(self):
        self.backend.set(0x0C000054)
        assert self.backend.get() == [0x0C000054]
        self.backend.set(0)
        assert self.backend.get() == []

    def test_existing_binding_is_not_a_conflict(self):
        self.api.isGlobalShortcutAvailable.return_value = False
        self.backend.set(0x13000007)
        self.api.isGlobalShortcutAvailable.assert_not_called()

    def test_rejected_binding_restores_previous_shortcut(self):
        original = self.api.setShortcut.side_effect
        calls = 0

        def reject_first(action, keys, flags):
            nonlocal calls
            calls += 1
            return original(action, [] if calls == 1 else keys, flags)

        self.api.setShortcut.side_effect = reject_first
        with self.assertRaises(ValueError):
            self.backend.set(0x0C000054)
        assert self.backend.get() == [0x13000007]

    def test_preferences_apply_and_clear(self):
        with patch.object(trash_current, "KDEShortcut", return_value=self.backend):
            prefs = trash_current.TrashCurrentPlugin().PluginPreferences(None)
        try:
            assert prefs.entry.get_text() == "Meta+Shift+Delete"
            prefs.entry.set_text("Ctrl+Alt+T")
            assert self.backend.get() == [0x13000007]
            prefs.apply_button.clicked()
            assert self.backend.get() == [0x0C000054]
            assert prefs.status.get_text() == "Shortcut saved."
            prefs.clear_button.clicked()
            assert self.backend.get() == []
            assert prefs.entry.get_text() == ""
        finally:
            prefs.destroy()

    def test_preferences_conflict_and_invalid_input(self):
        with patch.object(trash_current, "KDEShortcut", return_value=self.backend):
            prefs = trash_current.ShortcutPreferences()
        try:
            prefs.entry.set_text("invalid")
            prefs.apply_button.clicked()
            assert self.backend.get() == [0x13000007]
            self.api.isGlobalShortcutAvailable.return_value = False
            prefs.entry.set_text("Ctrl+Alt+T")
            prefs.apply_button.clicked()
            assert "already in use" in prefs.status.get_text()
            assert self.backend.get() == [0x13000007]
        finally:
            prefs.destroy()

    def test_preferences_without_kde(self):
        self.bus.name_has_owner.return_value = False
        prefs = trash_current.ShortcutPreferences()
        try:
            assert not prefs.entry.is_sensitive()
            assert "0.0 MB" in prefs.totals_label.get_text()
            assert "requires KDE Plasma" in prefs.status.get_text()
            self.api.setShortcut.assert_not_called()
        finally:
            prefs.destroy()

    def test_action_installed_without_preset(self):
        from tests import mkdtemp
        from pathlib import Path

        self.install_patch.stop()
        with patch.object(
            trash_current.GLib, "get_user_data_dir", return_value=mkdtemp()
        ):
            trash_current.KDEShortcut._install_action()
            path = (
                Path(trash_current.GLib.get_user_data_dir())
                / "kglobalaccel"
                / trash_current._COMPONENT
            )
            assert "X-KDE-Shortcuts=" not in path.read_text()
            path.write_text("Existing customized action")
            trash_current.KDEShortcut._install_action()
            assert path.read_text() == "Existing customized action"
