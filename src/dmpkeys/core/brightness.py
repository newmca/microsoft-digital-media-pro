"""Set one brightness percentage on all displays reported by Plasma."""
from __future__ import annotations

from fcntl import LOCK_EX, flock

from jeepney import DBusAddress, Properties, new_method_call
from jeepney.io.blocking import open_dbus_connection
from jeepney.wrappers import unwrap_msg

from .config import config_dir

SERVICE = "org.kde.ScreenBrightness"
PATH = "/org/kde/ScreenBrightness"
DISPLAY = SERVICE + ".Display"
STEP = 5


def adjust(connection, direction: str) -> None:
    def call(message):
        return unwrap_msg(connection.send_and_get_reply(message, timeout=5))

    root = DBusAddress(PATH, bus_name=SERVICE, interface=SERVICE)
    ((_, names),) = call(Properties(root).get("DisplaysDBusNames"))
    displays = {}
    for name in names:
        address = DBusAddress(f"{PATH}/{name}", bus_name=SERVICE, interface=DISPLAY)
        (properties,) = call(Properties(address).get_all())
        _, maximum = properties["MaxBrightness"]
        if maximum > 0:
            displays[address] = (properties["Brightness"][1], maximum)
    if not displays:
        raise RuntimeError("Plasma reports no displays with brightness control.")

    # Start from the mean so the first press doesn't favor any one monitor.
    current = round(100 * sum(value / maximum for value, maximum in displays.values()) / len(displays))
    target = min(100, max(0, current + (STEP if direction == "up" else -STEP)))
    for address, (_, maximum) in displays.items():
        # The second argument is PowerDevil's flags field. 0 keeps its on-screen indicator.
        call(new_method_call(address, "SetBrightness", "iu", (round(maximum * target / 100), 0)))


def adjust_locked(direction: str) -> None:
    directory = config_dir()
    directory.mkdir(parents=True, exist_ok=True)
    # KDE can start another shortcut process before the previous step has completed.
    with (directory / "brightness.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        with open_dbus_connection(bus="SESSION") as connection:
            adjust(connection, direction)
