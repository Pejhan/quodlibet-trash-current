# Trash the current track with a global shortcut

The `trash_current` event plugin works with stable Quod Libet 4.7.1.
On KDE Plasma, including Wayland, the global shortcut is configured directly
inside the plugin's preferences.

## Install and configure

1. Copy `trash_current.py` into
   `~/.config/quodlibet/plugins/` (create the directory if needed).
2. Restart Quod Libet, open **Plugins**, and enable **Trash Current Track**.
3. Select the plugin to show its preferences.
4. In **Global shortcut**, type a combination such as `Meta+Shift+Delete` or
   `Ctrl+Alt+T`, then click **Apply**. `Meta` means the Windows/Super key.

The current binding appears when preferences open. **Clear** removes it.
No shortcut is assigned by default, and existing choices are preserved.
Changes take effect immediately and are saved by KDE across restarts. Conflicts
are reported in the plugin preferences without replacing the existing binding.

Supported input includes Ctrl, Alt, Shift, and Meta/Super with letters, digits,
F1–F35, or named keys such as Delete, Insert, Space, Plus, Return, arrows,
Home, End, PageUp, and PageDown. Type the combination as text; this field does
not record key presses.

The plugin automatically registers its desktop action when preferences open.
There is no separate desktop-file installation or KDE settings step. The
accompanying `examples/quodlibet-trash-current.desktop` file is an optional template for manual installations.

## Behavior

Quod Libet must be running with the plugin enabled. The command snapshots the
current track, presents the player, and opens its normal trash confirmation.
Cancel leaves the file and library unchanged. Confirm moves the file to the
trash and removes it from the library using Quod Libet's existing implementation.
Repeated requests while confirmation is pending are ignored. The action also
works for the current paused track; it ignores streams, an empty player, and
configurations where trash is disabled. It never falls back to permanent deletion.

Use **Clear** in the plugin preferences to remove the binding. Disabling the
plugin stops handling requests but retains the saved shortcut for re-enabling.
The user plugin is independent of the stable installation and the development
checkout; it does not require modifying the player or changing its launcher.

## Other desktops

The built-in shortcut editor currently requires KDE Plasma. Other desktops
can bind this command through their own global shortcut settings:

```sh
gdbus call --session --dest io.github.quodlibet.TrashCurrent --object-path /io/github/quodlibet/TrashCurrent --method io.github.quodlibet.TrashCurrent.TrashCurrent
```

## Uninstall

Clear the shortcut in the plugin preferences, then disable the plugin.
Remove `trash_current.py` from your Quod Libet user plugins directory and
refresh the Plugins window or restart Quod Libet. You may also remove the
plugin's generated action at
`~/.local/share/kglobalaccel/quodlibet-trash-current.desktop`.

If you set `XDG_CONFIG_HOME` or `XDG_DATA_HOME`, use the corresponding
Quod Libet plugins and kglobalaccel directories instead of the default paths
shown above.

## Requirements

- Linux with Quod Libet 4.7.1. Other versions have not been verified here.
- KDE Plasma for configuring global shortcuts inside the plugin.
- Python D-Bus bindings (`dbus-python`) and the `gdbus` command from GLib.
- Quod Libet's usual Python and GTK dependencies.

These instructions target a normal desktop installation. Flatpak and Snap
installations have not been tested.

## Development and tests

The regression tests use Quod Libet's own test helpers, so a Quod Libet source
checkout with its `tests/` directory and test dependencies is required.
The plugin module under test is loaded from **this repository**.

From this repository's root:

```sh
QUODLIBET_SOURCE_DIR=/path/to/quodlibet python3 -m pytest
```

Run in a graphical session with D-Bus available. For headless testing, install
Xvfb and `pyvirtualdisplay`, which Quod Libet's test helpers can use. The helpers
isolate test user data and start a separate D-Bus session. Shortcut-service
calls are mocked; the tests do not assign real desktop shortcuts.

## License

GPL-2.0-or-later. See [COPYING](COPYING). This is an independent community
plugin for [Quod Libet](https://github.com/quodlibet/quodlibet).
