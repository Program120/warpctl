#!/usr/bin/env python3
"""Export the last completed Claude Code or Codex reply from a Warp tab."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

AgentKind = Literal["claude", "codex"]

WARP_DB = Path.home() / ".local/state/warp-terminal/warp.sqlite"
CODEX_SESSIONS = Path.home() / ".codex/sessions"
CLAUDE_PROJECTS = Path.home() / ".claude/projects"
ANSI_RE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)"
)
AGENT_RE = re.compile(r"(?:^|[;&|]\s*)(?:\S*/)?(claude|codex)(?:\s|$)")
SAFE_NAME_RE = re.compile(r"[^0-9A-Za-z._\-一-鿿]+")


@dataclass(frozen=True)
class WarpTab:
    visual_index: int
    tab_id: int
    title: str
    cwd: Path
    latest_agent: AgentKind | None


@dataclass(frozen=True)
class SessionReply:
    agent: AgentKind
    session_path: Path
    timestamp: str
    text: str


@dataclass(frozen=True)
class ExportResult:
    output_path: str
    tab_index: int
    tab_title: str
    cwd: str
    agent: AgentKind
    session_path: str
    reply_timestamp: str
    total_lines: int
    exported_lines: int


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Read Warp and local agent session files without modifying them, then "
            "export the final N logical lines of the latest completed reply."
        )
    )
    parser.add_argument(
        "--lines", "-n", type=int, default=30, help="Reply lines to export (default: 30)."
    )
    parser.add_argument(
        "--tab",
        default="current",
        help="Warp tab: 'current' or a 1-based visual index (default: current).",
    )
    parser.add_argument(
        "--agent",
        choices=("auto", "claude", "codex"),
        default="auto",
        help="Agent type (default: infer from the latest command block).",
    )
    parser.add_argument("--output", type=Path, help="Output .txt path (default: /tmp).")
    parser.add_argument("--db", type=Path, default=WARP_DB, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.lines < 1:
        parser.error("--lines must be at least 1")
    if args.tab != "current":
        try:
            index = int(args.tab)
        except ValueError as err:
            parser.error("--tab must be 'current' or a positive integer")
            raise AssertionError from err
        if index < 1:
            parser.error("--tab index must be at least 1")
        args.tab = index
    return args


def decode_blob(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def strip_terminal_codes(value: bytes | str | None) -> str:
    return ANSI_RE.sub("", decode_blob(value)).replace("\r", "").strip()


def open_warp_db(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"Warp database not found: {path}")
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def select_warp_tab(connection: sqlite3.Connection, requested: str | int) -> WarpTab:
    active_window = connection.execute(
        "SELECT active_window_id FROM app ORDER BY id LIMIT 1"
    ).fetchone()
    if active_window is None or active_window["active_window_id"] is None:
        raise RuntimeError("Warp has no active window in its database")
    window_id = int(active_window["active_window_id"])
    window = connection.execute(
        "SELECT active_tab_index FROM windows WHERE id = ?", (window_id,)
    ).fetchone()
    if window is None:
        raise RuntimeError(f"Warp active window {window_id} does not exist")

    tabs = connection.execute(
        "SELECT id, COALESCE(custom_title, '') AS title "
        "FROM tabs WHERE window_id = ? ORDER BY id",
        (window_id,),
    ).fetchall()
    if not tabs:
        raise RuntimeError("Warp active window has no tabs")
    visual_index = int(window["active_tab_index"]) + 1 if requested == "current" else requested
    if not isinstance(visual_index, int) or not 1 <= visual_index <= len(tabs):
        raise RuntimeError(
            f"Warp tab index {visual_index} is outside the available range 1..{len(tabs)}"
        )
    tab_row = tabs[visual_index - 1]
    tab_id = int(tab_row["id"])

    pane = connection.execute(
        "SELECT tp.cwd, tp.uuid FROM pane_nodes pn "
        "JOIN pane_leaves pl ON pl.pane_node_id = pn.id "
        "JOIN terminal_panes tp ON tp.id = pl.pane_node_id "
        "WHERE pn.tab_id = ? ORDER BY pl.is_focused DESC, tp.id LIMIT 1",
        (tab_id,),
    ).fetchone()
    if pane is None or not pane["cwd"]:
        raise RuntimeError(f"Warp tab {visual_index} has no terminal pane with a cwd")

    agent: AgentKind | None = None
    for block in connection.execute(
        "SELECT stylized_command FROM blocks WHERE pane_leaf_uuid = ? "
        "ORDER BY start_ts DESC, id DESC LIMIT 20",
        (pane["uuid"],),
    ):
        command = strip_terminal_codes(block["stylized_command"])
        match = AGENT_RE.search(command)
        if match:
            agent = match.group(1)  # type: ignore[assignment]
            break

    return WarpTab(
        visual_index=visual_index,
        tab_id=tab_id,
        title=str(tab_row["title"]) or f"tab-{visual_index}",
        cwd=Path(str(pane["cwd"])).resolve(),
        latest_agent=agent,
    )


def json_lines(path: Path):
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line_number, line in enumerate(handle, 1):
            try:
                yield line_number, json.loads(line)
            except json.JSONDecodeError:
                continue


def codex_session_cwd(path: Path) -> Path | None:
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            first = json.loads(next(handle))
    except (OSError, StopIteration, json.JSONDecodeError):
        return None
    payload = first.get("payload") if isinstance(first, dict) else None
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    return Path(cwd).resolve() if isinstance(cwd, str) and cwd else None


def latest_session(agent: AgentKind, cwd: Path) -> Path:
    if agent == "codex":
        candidates = [
            path
            for path in CODEX_SESSIONS.rglob("*.jsonl")
            if codex_session_cwd(path) == cwd
        ]
    else:
        project_dir = CLAUDE_PROJECTS / str(cwd).replace("/", "-")
        # Root JSONL files in Claude's cwd-derived project directory are primary
        # sessions. Some resumed/compacted sessions omit cwd on their first events,
        # so the directory mapping is more reliable than filtering file contents.
        candidates = list(project_dir.glob("*.jsonl")) if project_dir.is_dir() else []
    if not candidates:
        raise RuntimeError(f"No {agent} session found for cwd: {cwd}")
    return max(candidates, key=lambda path: path.stat().st_mtime_ns)


def extract_codex_reply(path: Path) -> SessionReply:
    completed: SessionReply | None = None
    fallback: SessionReply | None = None
    for _, event in json_lines(path):
        if event.get("type") != "event_msg":
            continue
        payload = event.get("payload")
        if not isinstance(payload, dict):
            continue
        event_type = payload.get("type")
        text = ""
        if event_type == "task_complete":
            text = payload.get("last_agent_message") or ""
        elif event_type == "agent_message" and payload.get("phase") == "final_answer":
            text = payload.get("message") or ""
        if not isinstance(text, str) or not text.strip():
            continue
        reply = SessionReply(
            agent="codex",
            session_path=path,
            timestamp=str(event.get("timestamp") or ""),
            text=text.strip(),
        )
        if event_type == "task_complete":
            completed = reply
        else:
            fallback = reply
    if completed is not None:
        return completed
    if fallback is not None:
        return fallback
    raise RuntimeError(f"No completed Codex reply found in: {path}")


def extract_claude_reply(path: Path) -> SessionReply:
    completed: SessionReply | None = None
    for _, event in json_lines(path):
        if event.get("type") != "assistant":
            continue
        message = event.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        if message.get("stop_reason") != "end_turn":
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        texts = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ]
        text = "\n".join(texts).strip()
        if text:
            completed = SessionReply(
                agent="claude",
                session_path=path,
                timestamp=str(event.get("timestamp") or ""),
                text=text,
            )
    if completed is None:
        raise RuntimeError(f"No completed Claude Code reply found in: {path}")
    return completed


def safe_filename(value: str) -> str:
    cleaned = SAFE_NAME_RE.sub("-", value).strip("-.")
    return cleaned[:48] or "warp-tab"


def export_reply(tab: WarpTab, reply: SessionReply, line_count: int, output: Path | None) -> ExportResult:
    lines = reply.text.splitlines() or [reply.text]
    selected = lines[-line_count:]
    if output is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        output = Path("/tmp") / (
            f"warp-{tab.visual_index}-{safe_filename(tab.title)}-"
            f"{reply.agent}-last-{min(line_count, len(lines))}-lines-{stamp}.txt"
        )
    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(selected).rstrip() + "\n", encoding="utf-8")
    return ExportResult(
        output_path=str(output),
        tab_index=tab.visual_index,
        tab_title=tab.title,
        cwd=str(tab.cwd),
        agent=reply.agent,
        session_path=str(reply.session_path),
        reply_timestamp=reply.timestamp,
        total_lines=len(lines),
        exported_lines=len(selected),
    )


def main() -> int:
    args = parse_args()
    try:
        with open_warp_db(args.db) as connection:
            tab = select_warp_tab(connection, args.tab)
        agent: AgentKind
        if args.agent == "auto":
            if tab.latest_agent is None:
                raise RuntimeError(
                    "Could not infer Claude Code or Codex from recent Warp command blocks; "
                    "pass --agent claude or --agent codex"
                )
            agent = tab.latest_agent
        else:
            agent = args.agent
        session = latest_session(agent, tab.cwd)
        reply = extract_codex_reply(session) if agent == "codex" else extract_claude_reply(session)
        result = export_reply(tab, reply, args.lines, args.output)
    except (FileNotFoundError, OSError, RuntimeError, sqlite3.Error) as err:
        print(f"export_last_reply: {err}", file=sys.stderr)
        return 1
    print(json.dumps(asdict(result), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
