#!/usr/bin/env python3
"""Control the running Warp terminal (and the agent inside it) from outside.

Subcommands:
  fill          paste a chunk of text into the current tab (CJK-safe)
  tab next     switch to the next tab (-n N to repeat)
  tab prev     switch to the previous tab (-n N to repeat)
  tab goto N    jump to tab N (1..9, mapped to Ctrl+N)
  new-tab       open a new tab (Alt+T per local config)
  kill          send double Ctrl+C — exits claude/codex CLIs
  paste-image   copy an image to the clipboard then send Ctrl+V (CLI consumes)
  select-option move from a verified current menu item to a target, then Enter
  raise         just raise/focus the Warp window

Assumes Wayland + GNOME (mutter), Warp already running, and ydotoold up.
Requires: wl-copy, wmctrl, ydotool. All keybinds live in SHORTCUTS below —
edit there if your Warp keybindings differ from the defaults.
"""

import argparse
import mimetypes
import shutil
import subprocess
import sys
import time
from pathlib import Path

WARP_WM_CLASS = "dev.warp.Warp.dev.warp.Warp"

# Linux evdev keycodes — see /usr/include/linux/input-event-codes.h
KEY_LEFTCTRL = 29
KEY_LEFTSHIFT = 42
KEY_LEFTALT = 56
KEY_TAB = 15
KEY_ENTER = 28
KEY_UP = 103
KEY_DOWN = 108
KEY_T = 20
KEY_V = 47
KEY_C = 46
KEY_1 = 2  # 1..9 map to evdev 2..10 contiguously

# Keybindings the script will send. Override here if your Warp keybindings
# differ — this is the single source of truth.
SHORTCUTS = {
    "paste_terminal":    (KEY_LEFTCTRL, KEY_LEFTSHIFT, KEY_V),  # Warp ingests
    "paste_passthrough": (KEY_LEFTCTRL, KEY_V),                  # inner CLI ingests
    "tab_next":          (KEY_LEFTCTRL, KEY_TAB),
    "tab_prev":          (KEY_LEFTCTRL, KEY_LEFTSHIFT, KEY_TAB),
    "new_tab":           (KEY_LEFTALT, KEY_T),                   # user-local default
    "interrupt":         (KEY_LEFTCTRL, KEY_C),
}

POST_ACTIVATE_DELAY = 0.12  # seconds between raising Warp and first keystroke
POST_PASTE_DELAY = 0.05     # gap between paste and a follow-up Enter
TAB_REPEAT_GAP = 0.03       # gap between repeated tab switches
INTERRUPT_GAP = 0.15        # gap between the two Ctrl+C presses
OPTION_NAV_GAP = 0.08       # gap between menu navigation keystrokes


def require(*tools: str) -> None:
    missing = [t for t in tools if shutil.which(t) is None]
    if missing:
        sys.exit(
            f"warpctl: required tool(s) not found in PATH: {', '.join(missing)}"
        )


def activate_warp(wm_class: str) -> None:
    r = subprocess.run(
        ["wmctrl", "-xa", wm_class], capture_output=True, text=True
    )
    if r.returncode != 0:
        sys.exit(
            f"warpctl: wmctrl could not activate window with class "
            f"'{wm_class}'. Is Warp running? stderr: {r.stderr.strip()}"
        )


def ydotool_chord(*keycodes: int) -> None:
    # Press each key down in order, then release in reverse.
    args = ["ydotool", "key"]
    for k in keycodes:
        args.append(f"{k}:1")
    for k in reversed(keycodes):
        args.append(f"{k}:0")
    subprocess.run(args, check=True)


def wl_copy(payload: bytes, mime_type: str) -> None:
    # -n suppresses the trailing newline wl-copy would otherwise append to
    # text payloads. Harmless for binary because the payload has no trailing
    # newline added in the first place.
    p = subprocess.Popen(
        ["wl-copy", "-n", "--type", mime_type], stdin=subprocess.PIPE
    )
    p.communicate(payload)
    if p.returncode != 0:
        sys.exit(f"warpctl: wl-copy failed (exit {p.returncode})")


# ---- subcommands ----

def cmd_fill(args) -> None:
    require("wl-copy", "wmctrl", "ydotool")
    text = " ".join(args.text)
    wl_copy(text.encode("utf-8"), "text/plain;charset=utf-8")
    activate_warp(args.wm_class)
    time.sleep(args.delay)
    ydotool_chord(*SHORTCUTS["paste_terminal"])
    if args.enter:
        time.sleep(POST_PASTE_DELAY)
        ydotool_chord(KEY_ENTER)


def cmd_tab(args) -> None:
    require("wmctrl", "ydotool")
    activate_warp(args.wm_class)
    time.sleep(args.delay)
    if args.direction == "next":
        for _ in range(args.repeat):
            ydotool_chord(*SHORTCUTS["tab_next"])
            time.sleep(TAB_REPEAT_GAP)
    elif args.direction == "prev":
        for _ in range(args.repeat):
            ydotool_chord(*SHORTCUTS["tab_prev"])
            time.sleep(TAB_REPEAT_GAP)
    elif args.direction == "goto":
        n = args.index
        if not (1 <= n <= 9):
            sys.exit(f"warpctl: tab goto INDEX must be 1..9 (got {n})")
        ydotool_chord(KEY_LEFTCTRL, KEY_1 + (n - 1))


def cmd_new_tab(args) -> None:
    require("wmctrl", "ydotool")
    activate_warp(args.wm_class)
    time.sleep(args.delay)
    ydotool_chord(*SHORTCUTS["new_tab"])


def cmd_kill(args) -> None:
    require("wmctrl", "ydotool")
    activate_warp(args.wm_class)
    time.sleep(args.delay)
    ydotool_chord(*SHORTCUTS["interrupt"])
    time.sleep(INTERRUPT_GAP)
    ydotool_chord(*SHORTCUTS["interrupt"])


def cmd_paste_image(args) -> None:
    require("wl-copy", "wmctrl", "ydotool")
    if args.path is not None:
        path = Path(args.path).expanduser().resolve()
        if not path.is_file():
            sys.exit(f"warpctl: image file not found: {path}")
        mt, _ = mimetypes.guess_type(str(path))
        if not mt or not mt.startswith("image/"):
            sys.exit(
                f"warpctl: not a recognized image type: {path} (mime: {mt})"
            )
        wl_copy(path.read_bytes(), mt)
    # else: trust that the clipboard already holds an image
    activate_warp(args.wm_class)
    time.sleep(args.delay)
    ydotool_chord(*SHORTCUTS["paste_passthrough"])


def cmd_select_option(args) -> None:
    require("wmctrl", "ydotool")
    if args.current < 1 or args.target < 1 or args.current > args.total or args.target > args.total:
        sys.exit(
            "warpctl: --current and --target must both be within 1..--total "
            f"(current={args.current}, target={args.target}, total={args.total})"
        )
    activate_warp(args.wm_class)
    time.sleep(args.delay)
    key = KEY_DOWN if args.target > args.current else KEY_UP
    for _ in range(abs(args.target - args.current)):
        ydotool_chord(key)
        time.sleep(OPTION_NAV_GAP)
    ydotool_chord(KEY_ENTER)


def cmd_raise(args) -> None:
    require("wmctrl")
    activate_warp(args.wm_class)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="warpctl",
        description="Control the running Warp terminal from outside.",
    )
    parser.add_argument(
        "--wm-class", default=WARP_WM_CLASS,
        help=f"Warp WM_CLASS to match (default: {WARP_WM_CLASS})",
    )
    parser.add_argument(
        "-d", "--delay", type=float, default=POST_ACTIVATE_DELAY,
        help=f"Seconds to wait after raising Warp before keys fire "
             f"(default: {POST_ACTIVATE_DELAY})",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fill = sub.add_parser("fill", help="Paste text into the current tab.")
    p_fill.add_argument("text", nargs="+",
                        help="Text to inject (multi-arg joined with space).")
    p_fill.add_argument("-e", "--enter", action="store_true",
                        help="Press Enter after pasting.")
    p_fill.set_defaults(func=cmd_fill)

    p_tab = sub.add_parser("tab", help="Switch tabs.")
    tab_sub = p_tab.add_subparsers(dest="direction", required=True)
    for name in ("next", "prev"):
        p = tab_sub.add_parser(name, help=f"Switch to the {name} tab.")
        p.add_argument("-n", "--repeat", type=int, default=1,
                       help="How many tabs to step (default: 1).")
        p.set_defaults(func=cmd_tab)
    p_goto = tab_sub.add_parser("goto", help="Jump to tab N (1..9).")
    p_goto.add_argument("index", type=int,
                        help="Tab number (1..9; maps to Ctrl+N).")
    p_goto.set_defaults(func=cmd_tab)

    p_new = sub.add_parser("new-tab", help="Open a new tab.")
    p_new.set_defaults(func=cmd_new_tab)

    p_kill = sub.add_parser("kill", help="Double Ctrl+C — exits claude/codex.")
    p_kill.set_defaults(func=cmd_kill)

    p_pi = sub.add_parser(
        "paste-image",
        help="Paste an image into the current tab (Ctrl+V passthrough).",
    )
    p_pi.add_argument("path", nargs="?", default=None,
                      help="Image file path. Omit to paste whatever's "
                           "already on the clipboard.")
    p_pi.set_defaults(func=cmd_paste_image)

    p_select = sub.add_parser(
        "select-option",
        help="Navigate a verified numbered menu and press Enter.",
    )
    p_select.add_argument("--current", type=int, required=True,
                          help="Currently highlighted 1-based item (verified visually).")
    p_select.add_argument("--target", type=int, required=True,
                          help="Target 1-based item to select.")
    p_select.add_argument("--total", type=int, required=True,
                          help="Total number of visible menu items.")
    p_select.set_defaults(func=cmd_select_option)

    p_raise = sub.add_parser("raise", help="Just raise/focus the Warp window.")
    p_raise.set_defaults(func=cmd_raise)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
