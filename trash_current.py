# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""Expose the normal trash confirmation for the current track over D-Bus."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import dbus
import dbus.service
from gi.repository import GLib, GObject, Gtk, Pango

from quodlibet import _, app, config, print_w
from quodlibet.plugins.events import EventPlugin
from quodlibet.qltk.delete import trash_songs
from quodlibet.util import trash


BUS_NAME = "io.github.quodlibet.TrashCurrent"
OBJECT_PATH = "/io/github/quodlibet/TrashCurrent"

_DAILY_MESSAGES = (
    _("😎 I know, right?"),
    _("🙌 That's what I'm talking 'bout."),
    _("😏 Pretty sweet, huh?"),
    _("💅 All in a day's work."),
    _("🥳 Look at you go!"),
    _("😌 Feels good, doesn't it?"),
    _("😁 Not too shabby, huh?"),
    _("🎉 Well, look at that!"),
    _("🍵 Go on, enjoy that for a second."),
    _("🫶 Gotta love a little win."),
    _("🚰 Let THAT sink in."),
    _("✨ Make a habit of surprising yourself."),
    _("🫂 Your past self would be proud."),
)


class DeletionTotals(GObject.GObject):
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_LAST, None, ())}

    def get(self):
        return (
            config.getint("plugins", "trash_current_saved_bytes", 0),
            config.getfloat("plugins", "trash_current_saved_seconds", 0.0),
        )

    def add(self, size, duration):
        saved_bytes, saved_seconds = self.get()
        config.set("plugins", "trash_current_saved_bytes", saved_bytes + size)
        config.set("plugins", "trash_current_saved_seconds", saved_seconds + duration)
        config.save()
        self.emit("changed")

    def text(self):
        size, duration = self.get()
        storage = (
            _("%.1f GB") % (size / 1_000_000_000)
            if size >= 1_000_000_000
            else _("%.1f MB") % (size / 1_000_000)
        )
        time = (
            _("%.1f Hrs") % (duration / 3600)
            if duration >= 3600
            else _("%.1f mins") % (duration / 60)
        )
        return _(
            "So far you've saved %(storage)s of storage amounting to %(duration)s."
            "\r\n\r\n"
            "%(message)s"
        ) % {
            "storage": storage,
            "duration": time,
            "message": _DAILY_MESSAGES[date.today().toordinal() % len(_DAILY_MESSAGES)],
        }


_totals = DeletionTotals()


# Qt key values used by KDE's shortcut service. Printable keys use Unicode.
_KEYS = {
    "Escape": 0x01000000,
    "Tab": 0x01000001,
    "Backspace": 0x01000003,
    "Return": 0x01000004,
    "Enter": 0x01000005,
    "Insert": 0x01000006,
    "Delete": 0x01000007,
    "Pause": 0x01000008,
    "Print": 0x01000009,
    "Home": 0x01000010,
    "End": 0x01000011,
    "Left": 0x01000012,
    "Up": 0x01000013,
    "Right": 0x01000014,
    "Down": 0x01000015,
    "PageUp": 0x01000016,
    "PageDown": 0x01000017,
    "Space": 0x20,
    "Plus": 0x2B,
}
_KEYS.update({f"F{i}": 0x01000030 + i - 1 for i in range(1, 36)})
_MODIFIERS = {
    "Meta": 0x10000000,
    "Ctrl": 0x04000000,
    "Alt": 0x08000000,
    "Shift": 0x02000000,
}
_COMPONENT = "quodlibet-trash-current.desktop"
_ACTION = [
    _COMPONENT,
    "_launch",
    "Quod Libet: Trash Current Track",
    "Trash Current Track",
]


def parse_shortcut(text):
    """Convert a single user-entered key combination to a Qt key value."""
    if not text.strip():
        return 0
    parts = [part.strip().lower() for part in text.split("+")]
    modifiers = {name.lower(): value for name, value in _MODIFIERS.items()}
    modifiers.update(super=_MODIFIERS["Meta"], control=_MODIFIERS["Ctrl"])
    result = 0
    for part in parts[:-1]:
        if part not in modifiers or result & modifiers[part]:
            raise ValueError(
                _("Use a shortcut such as Meta+Shift+Delete or Ctrl+Alt+T.")
            )
        result |= modifiers[part]
    key = parts[-1]
    key = {
        "del": "delete",
        "esc": "escape",
        "pgup": "pageup",
        "pgdown": "pagedown",
    }.get(key, key)
    named = {name.lower(): value for name, value in _KEYS.items()}
    if key in named:
        return result | named[key]
    if len(key) == 1 and key.isprintable() and len(key.upper()) == 1:
        return result | ord(key.upper())
    raise ValueError(
        _("Enter a letter, number, function key, or a key such as Delete.")
    )


def format_shortcut(value):
    if not value:
        return ""
    modifiers = [name for name, mask in _MODIFIERS.items() if value & mask]
    key = value & 0x01FFFFFF
    names = {code: name for name, code in _KEYS.items()}
    if key in names:
        name = names[key]
    elif 0x20 <= key <= 0x10FFFF and chr(key).isprintable():
        name = chr(key)
    else:
        raise ValueError(
            _("This shortcut cannot be edited here. Choose a new shortcut.")
        )
    if value & ~0x1FFFFFFF:
        raise ValueError(
            _("This shortcut cannot be edited here. Choose a new shortcut.")
        )
    return "+".join(modifiers + [name])


class KDEShortcut:
    """Manage the desktop's persistent binding, preserving existing choices."""

    def __init__(self):
        bus = dbus.SessionBus()
        if not bus.name_has_owner("org.kde.kglobalaccel"):
            raise ValueError(_("Shortcut editing here requires KDE Plasma."))
        self._api = dbus.Interface(
            bus.get_object("org.kde.kglobalaccel", "/kglobalaccel"),
            "org.kde.KGlobalAccel",
        )
        self._install_action()
        self._api.doRegister(_ACTION)
        # SetPresent, with autoloading: keep a saved binding, or leave it unset.
        self._api.setShortcut(_ACTION, dbus.Array([], signature="i"), dbus.UInt32(2))

    @staticmethod
    def _install_action():
        path = Path(GLib.get_user_data_dir()) / "kglobalaccel" / _COMPONENT
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        command = (
            "gdbus call --session --dest "
            + BUS_NAME
            + " --object-path "
            + OBJECT_PATH
            + " --method "
            + BUS_NAME
            + ".TrashCurrent"
        )
        with path.open("x", encoding="utf-8") as output:
            output.write(
                "[Desktop Entry]\nType=Application\n"
                "Name=Quod Libet: Trash Current Track\nIcon=user-trash\n"
                f"Exec={command}\nTerminal=false\nStartupNotify=false\n"
                "X-KDE-GlobalAccel-CommandShortcut=true\n"
            )

    def get(self):
        return list(self._api.shortcut(_ACTION))

    def set(self, key):
        previous = self.get()
        if (
            key
            and key not in previous
            and not self._api.isGlobalShortcutAvailable(key, "")
        ):
            raise ValueError(_("That shortcut is already in use. Choose another one."))
        requested = [key] if key else []
        # SetPresent | NoAutoloading: persist this explicit user choice.
        actual = list(
            self._api.setShortcut(
                _ACTION, dbus.Array(requested, signature="i"), dbus.UInt32(6)
            )
        )
        if actual != requested:
            self._api.setShortcut(
                _ACTION, dbus.Array(previous, signature="i"), dbus.UInt32(6)
            )
            raise ValueError(
                _("The shortcut could not be assigned. Choose another one.")
            )


class ShortcutPreferences(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._backend = None
        self.pack_start(
            Gtk.Label(label=_("Global shortcut"), xalign=0), False, False, 0
        )
        row = Gtk.Box(spacing=6)
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text(_("Not set"))
        self.entry.set_tooltip_text(
            _("For example: Meta+Shift+Delete. Meta is the Windows key.")
        )
        self.apply_button = Gtk.Button(label=_("Apply"))
        self.clear_button = Gtk.Button(label=_("Clear"))
        row.pack_start(self.entry, True, True, 0)
        row.pack_start(self.apply_button, False, False, 0)
        row.pack_start(self.clear_button, False, False, 0)
        self.pack_start(row, False, False, 0)
        self.status = Gtk.Label(xalign=0)
        self.status.set_line_wrap(True)
        self.status.set_max_width_chars(55)
        self.pack_start(self.status, False, False, 0)

        self.totals_label = Gtk.Label(xalign=0)
        self.totals_label.set_line_wrap(True)
        self.totals_label.set_margin_top(12)
        self.totals_label.set_max_width_chars(55)
        self.pack_start(self.totals_label, False, False, 0)
        self._update_totals(_totals)
        handler = _totals.connect("changed", self._update_totals)
        self.connect("destroy", lambda *_: _totals.disconnect(handler))

        self.apply_button.connect(
            "clicked", lambda *_: self._save(self.entry.get_text())
        )
        self.entry.connect("activate", lambda *_: self._save(self.entry.get_text()))
        self.clear_button.connect("clicked", lambda *_: self._save(""))
        try:
            self._backend = KDEShortcut()
            keys = self._backend.get()
            self.entry.set_text(format_shortcut(keys[0]) if keys else "")
            self.status.set_text(_("Enter a key combination, then click Apply."))
        except (dbus.DBusException, OSError, ValueError) as error:
            self._show_error(error)
            if self._backend is None:
                row.set_sensitive(False)
        self.show_all()

    def _update_totals(self, totals):
        text = totals.text()
        self.totals_label.set_text(text)
        font = self.totals_label.get_pango_context().get_font_description()
        size = Pango.attr_size_new(font.get_size() + 2 * Pango.SCALE)
        # Pango attribute ranges use UTF-8 byte offsets.
        size.start_index = len(text.rpartition("\r\n\r\n")[0].encode("utf-8")) + 4
        attributes = Pango.AttrList()
        attributes.insert(size)
        self.totals_label.set_attributes(attributes)

    def _show_error(self, error):
        if isinstance(error, ValueError):
            message = str(error)
        else:
            print_w(f"Could not configure trash shortcut: {error}")
            message = _("Could not configure the global shortcut. Please try again.")
        self.status.set_text(message)

    def _save(self, text):
        try:
            key = parse_shortcut(text)
            self._backend.set(key)
        except (dbus.DBusException, OSError, ValueError) as error:
            self._show_error(error)
        else:
            self.entry.set_text(format_shortcut(key))
            self.status.set_text(
                _("Shortcut saved.") if key else _("Shortcut cleared.")
            )


class TrashCurrentService(dbus.service.Object):
    def __init__(self):
        self._pending = None
        self._busy = False
        self._bus_name = dbus.service.BusName(
            BUS_NAME, bus=dbus.SessionBus(), do_not_queue=True
        )
        super().__init__(self._bus_name, OBJECT_PATH)

    @dbus.service.method(BUS_NAME, in_signature="", out_signature="b")
    def TrashCurrent(self):
        song = app.player.song if app.player else None
        if self._busy or song is None or not song.is_file or not trash.use_trash():
            return False

        # Snapshot the track before returning to the main loop. A track change
        # must not redirect an already requested trash operation to another song.
        self._busy = True
        self._pending = GLib.idle_add(self._confirm, song)
        return True

    def _confirm(self, song):
        self._pending = None
        try:
            # Do not fall back to permanent deletion if settings changed.
            if trash.use_trash():
                # Capture metadata while the file still exists. The helper only
                # calls remove() for successfully trashed songs; its return value
                # cannot distinguish success from cancellation or failure.
                try:
                    size = Path(song("~filename")).stat().st_size
                except OSError:
                    size = max(0, song("~#filesize", 0))
                duration = max(0, song("~#length", 0))
                librarian = app.library.librarian

                def removed(songs):
                    librarian.remove(songs)
                    if song in songs:
                        _totals.add(size, duration)

                app.window.present()
                trash_songs(app.window, [song], SimpleNamespace(remove=removed))
        finally:
            self._busy = False
        return GLib.SOURCE_REMOVE

    def close(self):
        if self._pending is not None:
            GLib.source_remove(self._pending)
            self._pending = None
        self.remove_from_connection()
        self._bus_name = None


class TrashCurrentPlugin(EventPlugin):
    PLUGIN_ID = "trash_current"
    PLUGIN_NAME = _("Trash Current Track")
    PLUGIN_DESC = _(
        "Allow a desktop shortcut to move the current track to the trash, "
        "using the normal confirmation dialog. "
        "Choose the shortcut in this plugin’s preferences on KDE Plasma."
    )
    PLUGIN_ICON = "user-trash"

    def PluginPreferences(self, parent):
        return ShortcutPreferences()

    def enabled(self):
        self._service = TrashCurrentService()

    def disabled(self):
        self._service.close()
        self._service = None
