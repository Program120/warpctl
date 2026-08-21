#!/usr/bin/env python3
"""Wake a supervisor when a Claude Code session may need UI inspection."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
from dataclasses import asdict, dataclass
from typing import Literal

WakeKind = Literal["ask-user-question", "terminal-stop", "jsonl-silent"]


@dataclass(frozen=True)
class WakeSignal:
    wake: Literal[True]
    kind: WakeKind
    timestamp: str | None = None
    reason: str | None = None
    idle_seconds: float | None = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Watch an append-only Claude Code JSONL session and exit when the UI "
            "may need inspection. A wake signal is not proof that the UI is paused."
        )
    )
    parser.add_argument(
        "--session",
        type=pathlib.Path,
        required=True,
        help="Claude Code session JSONL path.",
    )
    parser.add_argument(
        "--idle-seconds",
        type=float,
        default=300.0,
        help=(
            "Wake after this many seconds without JSONL growth, covering client-only "
            "dialogs and silent stalls (default: 300)."
        ),
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=2.0,
        help="Filesystem polling interval in seconds (default: 2).",
    )
    args = parser.parse_args()
    if args.idle_seconds <= 0:
        parser.error("--idle-seconds must be greater than zero")
    if args.poll_seconds <= 0:
        parser.error("--poll-seconds must be greater than zero")
    return args


def event_timestamp(event: dict[str, object]) -> str | None:
    timestamp = event.get("timestamp")
    return timestamp if isinstance(timestamp, str) else None


def wake_signal(event: dict[str, object]) -> WakeSignal | None:
    if event.get("type") != "assistant":
        return None

    message = event.get("message")
    if not isinstance(message, dict):
        return None

    content = message.get("content")
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "tool_use" and item.get("name") == "AskUserQuestion":
                return WakeSignal(
                    wake=True,
                    kind="ask-user-question",
                    timestamp=event_timestamp(event),
                    reason="AskUserQuestion",
                )

    stop_reason = message.get("stop_reason")
    if isinstance(stop_reason, str) and stop_reason and stop_reason != "tool_use":
        return WakeSignal(
            wake=True,
            kind="terminal-stop",
            timestamp=event_timestamp(event),
            reason=stop_reason,
        )
    return None


def emit(signal: WakeSignal) -> None:
    payload = {key: value for key, value in asdict(signal).items() if value is not None}
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def monitor(path: pathlib.Path, idle_seconds: float, poll_seconds: float) -> int:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"session JSONL does not exist: {resolved}")

    position = resolved.stat().st_size
    last_growth = time.monotonic()
    last_timestamp: str | None = None

    while True:
        size = resolved.stat().st_size
        if size < position:
            position = 0
        if size > position:
            last_growth = time.monotonic()
            with resolved.open("r", encoding="utf-8") as stream:
                stream.seek(position)
                while True:
                    start = stream.tell()
                    line = stream.readline()
                    if not line:
                        break
                    if not line.endswith("\n"):
                        position = start
                        break
                    position = stream.tell()
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    timestamp = event_timestamp(event)
                    if timestamp is not None:
                        last_timestamp = timestamp
                    signal = wake_signal(event)
                    if signal is not None:
                        emit(signal)
                        return 0

        idle_for = time.monotonic() - last_growth
        if idle_for >= idle_seconds:
            emit(
                WakeSignal(
                    wake=True,
                    kind="jsonl-silent",
                    timestamp=last_timestamp,
                    reason="no-jsonl-growth",
                    idle_seconds=round(idle_for, 3),
                )
            )
            return 0
        time.sleep(poll_seconds)


def main() -> int:
    args = parse_args()
    try:
        return monitor(args.session, args.idle_seconds, args.poll_seconds)
    except (FileNotFoundError, OSError) as err:
        print(f"monitor_claude_pause: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
