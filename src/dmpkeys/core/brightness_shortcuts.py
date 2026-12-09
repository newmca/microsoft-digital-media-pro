"""Receive Plasma's repeated shortcut events while a brightness key is held."""
from __future__ import annotations

import sys

from jeepney import HeaderFields, MatchRule, message_bus
from jeepney.io.blocking import open_dbus_connection
from jeepney.wrappers import DBusErrorResponse, unwrap_msg

from . import brightness, host, launchers, state
from .kde import BRIGHTNESS_COMPONENT, SERVICE, KdeShortcuts

UNIT = "dmpkeys-brightness.service"
COMPONENT_PATH = f"/component/{BRIGHTNESS_COMPONENT}"
COMPONENT_INTERFACE = "org.kde.kglobalaccel.Component"
EVENTS = ("globalShortcutPressed", "globalShortcutRepeated")


def _start_command() -> list[str]:
    return ["systemd-run", "--user", "--quiet", "--collect", f"--unit={UNIT}",
            *launchers.dmpkeys_command(), "watch-brightness"]


def configure_watcher(enabled: bool) -> None:
    # Resolve the desktop session's real config path on the host even when running in Flatpak.
    script = '''
set -eu
directory="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
file="$directory/io.github.newmca.DmpKeys.Brightness.desktop"
if [ -e "$file" ] && ! grep -qx 'X-DmpKeys-Managed=true' "$file"; then
    echo "A different program owns $file" >&2
    exit 1
fi
if [ "$1" = remove ]; then
    rm -f "$file"
else
    mkdir -p "$directory"
    tmp=$(mktemp "$directory/.dmpkeys-brightness.XXXXXX")
    trap 'rm -f "$tmp"' EXIT
    cat > "$tmp"
    mv "$tmp" "$file"
fi
'''
    command = _start_command()
    exec_line = " ".join(launchers.exec_quote(arg) for arg in command)
    config = ("[Desktop Entry]\nType=Application\nName=Digital Media Pro Keys brightness\n"
              "OnlyShowIn=KDE;\nNoDisplay=true\nX-DmpKeys-Managed=true\n"
              f"Exec={launchers.desktop_value_escape(exec_line)}\n")
    result = host.run(["sh", "-c", script, "sh", "write" if enabled else "remove"], input=config)
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    active = host.run(["systemctl", "--user", "is-active", "--quiet", UNIT]).returncode == 0
    if active == enabled:
        return
    result = host.run(command if enabled else ["systemctl", "--user", "stop", UNIT])
    if result.returncode:
        raise RuntimeError(result.stderr.strip())


def watch() -> None:
    bindings = state.load().kde_brightness
    if not bindings:
        return
    with open_dbus_connection(bus="SESSION") as events, open_dbus_connection(bus="SESSION") as control:
        for member in EVENTS:
            rule = MatchRule(type="signal", sender=SERVICE, interface=COMPONENT_INTERFACE,
                             path=COMPONENT_PATH, member=member)
            unwrap_msg(events.send_and_get_reply(message_bus.AddMatch(rule), timeout=5))
        shortcuts = KdeShortcuts(control)
        for direction, keys in bindings.items():
            shortcuts.set_brightness_keys(direction, keys)
        while True:
            event = events.receive()
            if (event.header.fields.get(HeaderFields.path) == COMPONENT_PATH
                    and event.header.fields.get(HeaderFields.member) in EVENTS):
                component, direction, _ = event.body
                if component == BRIGHTNESS_COMPONENT and direction in ("up", "down"):
                    try:
                        brightness.adjust(control, direction)
                    except (DBusErrorResponse, OSError, RuntimeError) as exc:
                        print(f"Can't change display brightness: {exc}", file=sys.stderr)
