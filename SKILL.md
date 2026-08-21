---
name: warpctl
description: Drive the running Warp terminal and the Claude Code/Codex UI inside it — paste/send text, switch Warp tabs, answer numbered menus, handle multi-question tabs and multi-select/custom answers, approve or revise plans, export the last completed reply to a text file, take verification screenshots, paste images, open tabs, interrupt agents, or raise Warp. Trigger for requests such as 填到/贴到/发到 Warp, 切 Warp tab, 回复好的, 选第 N 项, 批准计划, 修改计划, 多选全部, 提交确认, 导出最后 N 行, 截图 Warp, 退出 Claude/Codex. Do NOT use when the user only wants a shell command executed directly, Warp is not running, or the target is another terminal.
---

# Warp Control

`warpctl` — one Python script, several subcommands, all aimed at driving the running Warp terminal from outside it. Covers the common flows Claude needs when working with Warp + an agent (claude/codex) running inside a tab: drop text into the input field, switch between tabs, open a new tab, interrupt the inner agent, paste an image to the inner agent, or just bring Warp to the front.

## When to use

The user is asking Claude to act on Warp itself, not to run a command. Examples:

- "把这段贴到 warp 里" — `fill`
- "下一个 tab" / "切到第 3 个 tab" — `tab next` / `tab goto 3`
- "新开一个 tab" — `new-tab`
- "把 claude 关掉" / "退出 codex" — `kill`
- "Claude Code 确认框选第2个" — 先截图确认当前焦点和总项数，再 `select-option --current 1 --target 2 --total 5`
- "批准执行第二项 / 第三项修改计划" — 先截图读取批准框文本，再精确导航；修改计划后确认已进入普通输入框再 `fill -e`
- "多问题 tab 按指定答案全部提交" — 按 `Claude Code multi-question tabs` 流程逐页操作、逐页截图复核
- "把最后回复的后30行发给我" — `export_last_reply.py --tab current --lines 30` 后用文件方式发送
- "把这张图发给 claude" — `paste-image PATH`
- "把 warp 切到前面" — `raise`

## When NOT to use

- The user wants the command **executed** — use the `Bash` tool, don't bounce through a terminal window.
- Warp is not running — `warpctl` raises an existing window, it does not launch Warp.
- Target is a non-Warp terminal — the `dev.warp.Warp` WM_CLASS match and the keybinding assumptions are Warp-specific.
- X11-only session — `wl-copy` won't work; would need `xclip`/`xsel` adaptation.

## Prerequisites (verify quickly, don't belabor)

- `XDG_SESSION_TYPE=wayland` and a GNOME-class compositor that honors EWMH window activation (mutter does, for windows the user has interacted with recently).
- Tools on `PATH`: `wl-copy`, `wmctrl`, `ydotool`. The script's `require()` aborts with a clear message if any is missing.
- `ydotoold` running, with the socket reachable at the default path. Check: `ls /run/user/$(id -u)/.ydotool_socket && pgrep -af ydotoold`.
- Warp already open — every subcommand begins with a window raise via `wmctrl -xa`.

If something is missing, tell the user exactly what — don't silently fall back to character-by-character typing (the entire point of the clipboard route for `fill` is to avoid that path).

## Subcommands

```bash
SCRIPT=~/workspace/common_work/skills/skills/warpctl/scripts/warpctl.py

# Drop text into the current tab. CJK + ASCII mixed is safe (clipboard route).
$SCRIPT fill "你好 hello world"
$SCRIPT fill -e "ls -la"                    # auto-submit
$SCRIPT fill -d 0.3 "测试"                  # bump activation delay if slow

# Switch tabs.
$SCRIPT tab next                            # → next tab
$SCRIPT tab prev                            # → previous tab
$SCRIPT tab next -n 3                       # step right 3 times
$SCRIPT tab goto 3                          # jump to tab 3 (Ctrl+3); 1..9 only

# Capture the current full desktop for before/after verification (GNOME portal, no UI).
python3 "$(dirname "$SCRIPT")/capture_desktop.py" --output /tmp/warp-before.png

# Wake a supervisor when Claude Code may have paused. This is only a wake signal;
# always inspect a fresh screenshot before deciding that the UI is actually paused.
python3 "$(dirname "$SCRIPT")/monitor_claude_pause.py" \
  --session ~/.claude/projects/<project>/<session>.jsonl \
  --idle-seconds 300

# Select an item in a verified Claude Code/Codex menu.
# Only run after a fresh screenshot confirms the current highlight and item count.
$SCRIPT select-option --current 1 --target 2 --total 5

# Open a new tab (sends Alt+T on this machine — see SHORTCUTS).
$SCRIPT new-tab

# Exit the claude/codex CLI running in the current tab (double Ctrl+C).
$SCRIPT kill

# Paste an image to the inner agent (sends Ctrl+V — passthrough, not Ctrl+Shift+V).
$SCRIPT paste-image /tmp/diagram.png        # copies file to clipboard first
$SCRIPT paste-image                          # trusts whatever is already on the clipboard

# Export the last completed agent reply to a text file (read-only).
python3 "$(dirname "$SCRIPT")/export_last_reply.py" --tab current --lines 30
python3 "$(dirname "$SCRIPT")/export_last_reply.py" --tab 3 --agent claude --lines 50

# Just raise the Warp window without sending any keys.
$SCRIPT raise
```

Global flags (apply to every subcommand, must appear before the subcommand):

| Flag              | Default                       | Purpose                                                |
|-------------------|-------------------------------|--------------------------------------------------------|
| `--wm-class`      | `dev.warp.Warp.dev.warp.Warp` | Override Warp's WM_CLASS (rare — Warp's class is stable). |
| `-d`, `--delay`   | `0.12`                        | Seconds between raising Warp and the first keystroke.  |

## Keybindings assumed (single source of truth: `SHORTCUTS` dict in script)

| Action                  | Keys                | Notes                                                 |
|-------------------------|---------------------|-------------------------------------------------------|
| `fill` paste            | Ctrl+Shift+V        | Warp ingests (terminal-standard paste).               |
| `paste-image` paste     | Ctrl+V              | Passthrough — inner CLI (claude/codex) ingests.       |
| `tab next`              | Ctrl+Tab            | Warp Linux default.                                   |
| `tab prev`              | Ctrl+Shift+Tab      | Warp Linux default.                                   |
| `tab goto N`            | Ctrl+N (N=1..9)     | Warp Linux default.                                   |
| `new-tab`               | Alt+T               | User-local. (Warp's stock default is Ctrl+T.)         |
| `kill`                  | Ctrl+C × 2          | 150 ms gap so the inner CLI's first-press confirm fires. |

If any of these don't match the user's Warp keybindings, edit `SHORTCUTS` at the top of `scripts/warpctl.py`. Every subcommand consults that dict — no duplication.

## How it works

Every subcommand follows the same shape:

1. `require()` — verify the external tools needed for this subcommand are on PATH.
2. (For `fill` / `paste-image`) `wl_copy()` — push the payload to the Wayland clipboard with an explicit MIME type. `text/plain;charset=utf-8` for `fill`; `mimetypes.guess_type()` (must start with `image/`) for `paste-image`.
3. `activate_warp()` — `wmctrl -xa dev.warp.Warp.dev.warp.Warp` to raise + focus the existing Warp window via EWMH `_NET_ACTIVE_WINDOW`. Aborts with a clear message on failure.
4. `time.sleep(delay)` — give mutter a beat to actually surface the window before keys fire.
5. `ydotool_chord(...)` — press the keys down in order, release in reverse, using raw Linux evdev keycodes. Handles modifiers cleanly.

### Why clipboard for `fill`, not `ydotool type`

`ydotool type` translates each character to evdev keycodes via the kernel keymap. ASCII survives; CJK / emoji / most Unicode beyond Latin-1 either drop, get `?`-replaced, or compose into the wrong characters. The clipboard route sidesteps the keymap entirely — Warp pastes raw UTF-8 bytes.

Trade-off: every `fill` and `paste-image` clobbers the user's clipboard. No save/restore is done — keep it in mind if a user has long-lived clipboard contents they care about.

### Why Ctrl+V (not Ctrl+Shift+V) for `paste-image`

Terminal convention: **Ctrl+Shift+V** is intercepted by the terminal (Warp inserts the clipboard text into its input field), **Ctrl+V** passes through to the foreground process. Claude Code / Codex CLI handle their own clipboard reads when they see Ctrl+V — text gets inserted, images get cached locally and shown as `[Image #N]`. We want that behavior for `paste-image`, so we use Ctrl+V.

## Safety protocol for interactive UI

Treat Claude Code/Codex terminal prompts as a state machine, not as a fixed sequence of keypresses.

1. Capture a **fresh** screenshot immediately before every state-changing action. Read the visible question text, option count, current green highlight, whether it is single-select/multi-select, and whether the UI is still thinking.
2. If the UI says `Thinking…`, `Spinning…`, `Fermenting…`, or otherwise changes between screenshots, do not send keys. Wait for a stable prompt and recapture.
3. Send the smallest atomic action possible (one navigation step, one Enter, one paste, or one group of identical Space toggles whose starting state was verified).
4. Capture another screenshot immediately afterward and verify the expected state transition. Never chain later actions on the assumption that an earlier action worked.
5. If the prompt disappears, the agent emits a new question, or the recorded answer differs, stop and report the UI race. Do not continue from stale coordinates/focus assumptions.
6. For destructive, permission-bypassing, or outward-facing choices, require explicit user direction. Choosing `Tell Claude what to change` is not approval to execute.
7. Before final multi-question submission, review every answer on the `Submit` page and verify focus is on `Submit answers`, not `Cancel`.
8. Text visually present in Claude Code's prompt area may be predictive/ghost text generated as a suggestion for what the user might ask next. It is **not** an unsent user draft and carries no authorization to send. Never press Enter merely to “preserve” it, and never prepend it to a new user instruction. Unless the user explicitly says they typed it and want it retained, treat it as disposable UI suggestion text and replace it with the user's actual message.
9. For this user's “盯着他/盯着 CC” workflow, run `scripts/monitor_claude_pause.py` and treat every result only as a **wake signal**, not proof that the current UI is paused. The helper wakes on `AskUserQuestion`, on any non-tool terminal `stop_reason` (including `end_turn`, `stop_sequence`, `max_tokens`, `pause_turn`, and `refusal`), and after a default 300 seconds without JSONL growth. The terminal-reason coverage matters because API response failures such as `The operation timed out` can end with `stop_sequence`, not `end_turn`; the silence fallback separately covers client-only dialogs such as Rewind or stalls that never append a usable event. After a signal, capture a fresh screenshot and call it paused only when the current UI visibly presents an actionable prompt or idle input **and** shows no `Running`, `Thinking`, `Waiting for N background agent(s)`, active shell, or active agent row. If truly paused, send the screenshot, make no selection/reply/approval, then relock. If it is still running, report that accurately and restart monitoring from the new JSONL end; never describe a running screenshot as paused.

### Distinguishing prompt suggestions from real drafts

- Default rule: apparent prefilled text in the Claude Code input area is a suggestion, not user-authored content.
- Use the reversible **space probe** when distinction matters: type exactly one Space without pressing Enter, then immediately screenshot. Predictive/ghost text disappears as soon as real input begins; a real draft remains visible with only the probe space appended. Press Backspace exactly once afterward to remove the probe and restore the input state.
- Never leave the probe space behind, never combine the probe with Enter, and stop if the UI changes before the cleanup Backspace.
- Conversation history above the input is durable evidence of sent content; text only in the bottom input area is not.
- Do not infer authorship from how complete or contextually appropriate the sentence looks—predictive suggestions are intentionally plausible.
- When the user asks to send a new message, paste the new message as the sole intended content. Do not submit the visible suggestion first or merge it into the user's message.
- If preserving existing input truly matters and authorship cannot be established, stop and ask rather than sending it. Explicit user instruction is the only authority to preserve or submit pre-existing input.

### Plan approval and revision prompts

A typical post-plan prompt may contain `Yes, and bypass permissions`, `Yes, manually approve edits`, and `Tell Claude what to change`. Option labels vary, so always read the current screenshot instead of assuming positions.

- For this user, the established phrase **“确认执行” means approve the plan with bypass permissions by default**. Treat it as explicit authorization to choose `Yes, and bypass permissions`; use manual approval only when the user specifically asks for 手动批准/逐项确认/不要免审. Other phrases that explicitly authorize bypass include `bypass`、`免审`、`跳过权限确认`.
- If the user requests execution with bypass at the original plan prompt, select the visible `Yes, and bypass permissions` option and recapture. Do not confuse it with `Yes, manually approve edits`.
- If manual approval was selected by mistake and execution has already begun, recover without restarting the session:
  1. At the next manual tool-permission dialog, press `Esc` once to cancel that pending action, then recapture and require the normal Claude Code input/status area to be visible. Canceling the dialog does not cancel the whole plan, but that one blocked action may need to be retried.
  2. Use `Shift+Tab` as one atomic action at a time. After every press, recapture and read the literal bottom status; permission modes cycle, so never assume a fixed number of presses.
  3. Stop only when the status explicitly says `bypass permissions on`. `accept edits on`, `plan mode on`, and `manual mode on` are different states and are not sufficient.
  4. Press Enter once to confirm the selected mode if the UI still presents it as a highlighted status choice, then recapture. Success requires `bypass permissions on` to remain visible in the normal input area with no permission dialog open.
  5. If the canceled tool action did not resume automatically, send a minimal continuation such as `继续按已批准的方案执行。`, then recapture and verify new Thinking/tool activity while the bypass status remains visible.
- Do not use `Esc`, repeated `Shift+Tab`, or Enter blindly while the agent is Thinking or while another interactive question is visible. Permission bypass is security-relevant, so keep before/after screenshots and record the correction honestly.
- To request plan changes, select `Tell Claude what to change`, recapture to confirm the approval menu closed and an ordinary input prompt is visible, then use `fill -e`.
- UI races are possible: the agent can replace the feedback input with a new `AskUserQuestion` between screenshot and paste. After sending, recapture and confirm the literal feedback text appears in the conversation. If it does not, treat the send as failed and retry from the newly visible state.

## Claude Code multi-question tabs

For a single `AskUserQuestion` containing multiple questions, Claude Code 2.1.224 renders question tabs plus a final `Submit` tab. Always take a fresh screenshot before and after each state-changing step.

### Single choice

- Navigate options with Up/Down. Enter records the focused normal option and advances to the next question tab.
- `Type something.` is special: highlight it, paste/type the custom text **directly while it remains highlighted**, then press Enter. Pressing Enter on an empty `Type something.` cancels the whole question set instead of opening a nested editor.
- Successful custom submission is evidenced by the next question tab becoming active; the final `Submit` review must show the literal custom text.

### Multi-select

- Space toggles the focused normal option while preserving earlier selections. The component also supports `a` select all, `n` select none, and `i` invert, but explicit per-item Space toggles are safer when the user requests exact choices or a custom item must be included.
- A robust per-item sequence is: Space to check current item → Down → screenshot after a small batch. Confirm every expected `[✓]` and that the focus is on the intended next item.
- When `Type something.` is focused, paste/type the text directly. The custom item becomes checked automatically and existing normal-item checkmarks remain selected.
- Do **not** press Enter immediately after typing a multi-select custom answer. First screenshot and verify both the text and every prior checkmark.
- Move Down to `Next →`, screenshot again to verify focus moved off the text without clearing selections, then Enter to advance.

### Navigation and final submission

- The top row supports Tab/Arrow-key question navigation, but use each question's natural Enter/`Next →` transition when possible because it records the answer and makes state easier to verify.
- Answered tabs remain visible in the top row. Never infer that a tab is answered solely from its color; rely on the final review.
- On the final `Submit` tab, compare all displayed answers with the user's request—including custom text and all multi-select values.
- Only press Enter when `Submit answers` is visibly focused rather than `Cancel`.
- After submitting, recapture and require a visible `User answered Claude's questions` record containing all answers before claiming success.

## Common failure modes & fixes

- **`fill` exits 0 but the input field is empty** — paste chord fired before Warp had focus. Bump `-d` to `0.3` or `0.5`.
- **`paste-image` puts a path string in the prompt instead of an image** — the CLI saw text on the clipboard, not image bytes. Check `wl-paste --list-types`; should include `image/png` (or whatever you sent). Sometimes a clipboard manager (`clipman`, `wl-clipboard-history`) races and downgrades to text — disable it briefly to test.
- **`tab goto N` jumps to wrong tab or does nothing** — Warp's tab-jump keybind isn't Ctrl+N on this install. Open Warp Settings → Keybindings, find the actual binding, edit `SHORTCUTS["tab_goto_*"]` accordingly (or open an issue and we'll generalize to a parameterized key).
- **`kill` only sends one Ctrl+C and the agent stays alive** — inner CLI debounces or remaps Ctrl+C. Increase `INTERRUPT_GAP` constant in the script (currently 150 ms) or send a third press.
- **`new-tab` does nothing** — Alt+T isn't the local binding. Check Warp Settings → Keybindings for "New tab", edit `SHORTCUTS["new_tab"]`.
- **`wmctrl: Cannot open display` / `Authorization required` in a background shell** — import the live user-session environment before running `warpctl`:
  ```bash
  export DISPLAY="$(systemctl --user show-environment | sed -n 's/^DISPLAY=//p')"
  export XAUTHORITY="$(systemctl --user show-environment | sed -n 's/^XAUTHORITY=//p')"
  export WAYLAND_DISPLAY="$(systemctl --user show-environment | sed -n 's/^WAYLAND_DISPLAY=//p')"
  export XDG_RUNTIME_DIR="/run/user/$(id -u)"
  ```
  Verify with `DISPLAY="$DISPLAY" XAUTHORITY="$XAUTHORITY" wmctrl -lx | grep -i warp` before sending any key.
- **`wmctrl: ... could not activate ...` with a valid display** — Warp isn't running, or mutter denied activation because the window has no recent user interaction. Do not fall back to blind global ydotool keystrokes.
- **Pause monitor keeps running after an API timeout or while Claude Code visibly shows Rewind/Interrupted or an idle prompt** — a watcher that only checks `AskUserQuestion`/`end_turn` misses terminal `stop_sequence` events, while client-only dialogs may append no event at all. Replace it with `scripts/monitor_claude_pause.py`; keep its 300-second silence fallback enabled, then use a fresh screenshot as the only pause verdict.
- **`Type something.` disappears after Enter** — empty Enter cancels the question set. Ask the agent to recreate the same questions, then highlight `Type something.` and directly paste text before Enter.
- **Feedback text was not sent even though `fill -e` exited 0** — the UI changed between screenshot and paste. Recapture; confirm whether a new question consumed Enter as a selection. Only report success when the literal text appears in conversation history.
- **Multi-select custom text cleared previous choices** — stop before `Next`; recapture and reselect. Correct behavior in 2.1.224 preserves prior checks, so a mismatch means focus or UI state was different.
- **`Permission denied` on `.ydotool_socket`** — `ydotoold` started by a different user, or socket has the wrong owner. Restart `ydotoold` as the current user, or `export YDOTOOL_SOCKET=/correct/path`.

## Files

- `scripts/warpctl.py` — Warp activation, CJK-safe text paste, tab control, exact option navigation, image paste, and agent interruption. All keybindings are centralized in `SHORTCUTS`.
- `scripts/capture_desktop.py` — one-shot GNOME portal screenshot with `interactive:false`; supports `--output`, used for before/after UI verification. It does not touch KMS, restart graphics services, or generate repeated input.
- `scripts/monitor_claude_pause.py` — one-shot JSONL wake monitor for `AskUserQuestion`, all non-tool terminal stop reasons, and JSONL silence. Its output never substitutes for a current screenshot/UI verdict.
- `scripts/export_last_reply.py` — read-only Warp SQLite + Claude/Codex session JSONL lookup; exports the final N logical lines of the last completed agent reply to a text file.

## Adapting to other terminals

The pipeline (clipboard → raise → keystroke) is generic. To target a different terminal:

1. Find its WM_CLASS via `wmctrl -lx`. Pass with `--wm-class` or change `WARP_WM_CLASS`.
2. Confirm its paste shortcuts (terminal-ingest vs passthrough may differ). Edit `SHORTCUTS["paste_terminal"]` / `SHORTCUTS["paste_passthrough"]`.
3. Find tab-switch and new-tab bindings; update `SHORTCUTS` accordingly.

The CJK-safety property comes from the clipboard, not from anything Warp-specific — it carries over to any terminal that respects clipboard paste.
