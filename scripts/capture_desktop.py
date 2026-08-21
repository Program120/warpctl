#!/usr/bin/env python3
"""Capture the current GNOME Wayland desktop via xdg-desktop-portal."""

from __future__ import annotations

import argparse
import pathlib
import shutil
import sys
import time
import urllib.parse

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture the full desktop without opening the interactive GNOME UI."
    )
    parser.add_argument(
        "--output",
        "-o",
        type=pathlib.Path,
        default=pathlib.Path("/tmp/warpctl-desktop.png"),
        help="Destination PNG path (default: /tmp/warpctl-desktop.png).",
    )
    parser.add_argument(
        "--timeout", type=int, default=30, help="Portal response timeout in seconds."
    )
    return parser.parse_args()


def capture(output: pathlib.Path, timeout_seconds: int) -> pathlib.Path:
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    sender = bus.get_unique_name().lstrip(":").replace(".", "_")
    token = f"warpctl_{int(time.time() * 1000)}"
    expected_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
    loop = GLib.MainLoop()
    result: dict[str, object] = {}

    def on_response(
        connection: Gio.DBusConnection,
        sender_name: str,
        object_path: str,
        interface_name: str,
        signal_name: str,
        parameters: GLib.Variant,
        user_data: object,
    ) -> None:
        code, values = parameters.unpack()
        result["code"] = code
        result["values"] = values
        loop.quit()

    def subscribe(request_path: str) -> int:
        return bus.signal_subscribe(
            "org.freedesktop.portal.Desktop",
            "org.freedesktop.portal.Request",
            "Response",
            request_path,
            None,
            Gio.DBusSignalFlags.NONE,
            on_response,
            None,
        )

    subscription = subscribe(expected_path)
    options = {
        "interactive": GLib.Variant("b", False),
        "handle_token": GLib.Variant("s", token),
    }
    reply = bus.call_sync(
        "org.freedesktop.portal.Desktop",
        "/org/freedesktop/portal/desktop",
        "org.freedesktop.portal.Screenshot",
        "Screenshot",
        GLib.Variant("(sa{sv})", ("", options)),
        GLib.VariantType("(o)"),
        Gio.DBusCallFlags.NONE,
        timeout_seconds * 1000,
        None,
    )
    actual_path = reply.unpack()[0]
    if actual_path != expected_path:
        bus.signal_unsubscribe(subscription)
        subscription = subscribe(actual_path)

    timed_out = {"value": False}

    def on_timeout() -> bool:
        timed_out["value"] = True
        loop.quit()
        return False

    timeout_id = GLib.timeout_add_seconds(timeout_seconds, on_timeout)
    loop.run()
    if not timed_out["value"]:
        GLib.source_remove(timeout_id)
    bus.signal_unsubscribe(subscription)

    if timed_out["value"]:
        raise TimeoutError(f"portal did not respond within {timeout_seconds} seconds")
    if result.get("code") != 0:
        raise RuntimeError(f"portal screenshot failed: {result!r}")
    values = result.get("values")
    if not isinstance(values, dict) or "uri" not in values:
        raise RuntimeError(f"portal returned no screenshot URI: {result!r}")
    uri = str(values["uri"])
    source = pathlib.Path(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
    if not source.is_file():
        raise FileNotFoundError(f"portal screenshot file does not exist: {source}")
    destination = output.expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return destination


def main() -> int:
    args = parse_args()
    try:
        output = capture(args.output, args.timeout)
    except (FileNotFoundError, OSError, RuntimeError, TimeoutError) as err:
        print(f"capture_desktop: {err}", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
