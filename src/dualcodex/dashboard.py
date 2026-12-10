import json
import os
import select
import shutil
import signal
import sys
import termios
import textwrap
import time
import tty

from .presentation import local_time, terminal_text

COLORS = {"muted": "90", "green": "32", "yellow": "33", "red": "31", "title": "1"}
AUTH = {
    "connected": "Connected",
    "unchecked": "Unchecked",
    "unknown": "Unavailable",
    "needs_attention": "Needs attention",
    "signed_out": "Signed out",
    "creating": "Setup pending",
    "reauth": "Sign-in pending",
    "removing": "Removal pending",
}


def countdown(seconds, passed=False):
    if seconds is None:
        return "Unavailable"
    if passed:
        return "Reset time passed"
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    days, hours = divmod(minutes // 60, 24)
    if days:
        return f"{days}d {hours}h"
    return f"{hours}h {minutes % 60}m" if hours else f"{minutes}m"


def _usage_lines(name, window):
    if window is None:
        return [(f"{name} usage  Unavailable", "muted")]
    remaining = window["remaining_percent"]
    lines = []
    if remaining is None:
        lines.append((f"{name} usage  Unavailable", "muted"))
    else:
        color = "red" if remaining == 0 else "yellow" if remaining <= 20 else "green"
        filled = round(remaining / 10)
        bar = "█" * filled + "░" * (10 - filled)
        lines.append(
            (
                f"{name}  [{bar}]  {remaining:g}% remaining  ·  {window['used_percent']:g}% used",
                color,
            )
        )
    lines.append(
        (
            (
                f"  Reset  {local_time(window['resets_at'])}  ·  "
                f"{countdown(window['seconds_until_reset'], window['reset_time_passed'])}"
            ),
            None,
        )
    )
    return lines


def _credits(value):
    if value is None:
        return "Unavailable"
    if value["unlimited"] is True:
        return "Unlimited"
    if value["balance"] is not None:
        return terminal_text(value["balance"])
    if value["has_credits"] is False:
        return "None reported"
    if value["has_credits"] is True:
        return "Available, balance unavailable"
    return "Unavailable"


def lines(report):
    active = terminal_text(report["active_account"] or "None selected")
    yield "DUALCODEX USAGE", "title"
    yield f"Active account  {active}  ·  Manual selection", None
    if not report["accounts"]:
        yield "No accounts. Run dualcodex setup to get started.", None
    for item in report["accounts"]:
        yield "", None
        status = "ACTIVE" if item["active"] else "INACTIVE"
        freshness = item["usage_status"].upper()
        yield f"{terminal_text(item['name'])}  ·  {status}  ·  {freshness}", "title"
        yield f"Plan  {terminal_text(item['plan'] or 'Unavailable')}", None
        yield f"Authentication  {AUTH.get(item['authentication'], 'Unavailable')}", None
        yield from _usage_lines("5-hour", item["five_hour"])
        yield from _usage_lines("Weekly", item["weekly"])
        yield f"Additional credits  {_credits(item['credits'])}", None
        if item["available_reset_credits"] is not None:
            yield f"Available reset credits  {item['available_reset_credits']}", None
        yield (
            f"Last successful refresh  {local_time(item['last_successful_refresh'])}",
            None,
        )
        if item["problem"]:
            yield terminal_text(item["problem"]), "yellow"
            if item["retry_after"]:
                yield f"Next eligible retry  {local_time(item['retry_after'])}", None


def render(report, *, width, color):
    for line, style in lines(report):
        for part in textwrap.wrap(
            line, width=max(12, width), break_on_hyphens=False
        ) or [""]:
            yield f"\033[{COLORS[style]}m{part}\033[0m" if color and style else part


def print_report(report, *, json_output, plain, compact=False):
    if json_output:
        if compact:
            print(json.dumps(report, ensure_ascii=True), flush=True)
        else:
            print(json.dumps(report, ensure_ascii=True, indent=2), flush=True)
    else:
        color = sys.stdout.isatty() and not plain and "NO_COLOR" not in os.environ
        width = (
            shutil.get_terminal_size((96, 24)).columns if sys.stdout.isatty() else 96
        )
        print("\n".join(render(report, width=width, color=color)), flush=True)


def watch(usage, interval, *, json_output=False, plain=False, force=False):
    if (
        json_output
        or plain
        or not (sys.stdin.isatty() and sys.stdout.isatty())
        or os.getenv("TERM") == "dumb"
    ):
        while True:
            problems = usage.refresh(force=force, interval=interval)
            print_report(
                usage.view(problems), json_output=json_output, plain=plain, compact=True
            )
            force = False
            time.sleep(interval)
    fd = sys.stdin.fileno()
    initial = termios.tcgetattr(fd)
    offset = 0
    next_refresh = 0
    problems = {}
    pending = b""

    def finish(_signum, _frame):
        raise KeyboardInterrupt

    handlers = {
        sig: signal.signal(sig, finish) for sig in (signal.SIGTERM, signal.SIGHUP)
    }
    try:
        tty.setcbreak(fd)
        sys.stdout.write("\033[?1049h\033[?25l")
        while True:
            if time.monotonic() >= next_refresh:
                problems = usage.refresh(force=force, interval=interval)
                next_refresh = time.monotonic() + interval
                force = False
            width, height = shutil.get_terminal_size((80, 24))
            height = max(1, height - 1)
            rows = list(
                render(
                    usage.view(problems),
                    width=width,
                    color="NO_COLOR" not in os.environ,
                )
            )
            offset = max(0, min(offset, len(rows) - height))
            footer = "↑/↓ or j/k Scroll  r Refresh  q Quit"
            sys.stdout.write(
                "\033[H\033[2J" + "\r\n".join(rows[offset : offset + height])
            )
            sys.stdout.write(f"\033[{height + 1};1H{footer[: max(1, width - 1)]}")
            sys.stdout.flush()
            if not select.select([fd], [], [], 1)[0]:
                pending = b""
                continue
            raw = os.read(fd, 64)
            if not raw:
                return
            pending += raw
            while pending:
                if pending.startswith(b"\x1b"):
                    if pending in (b"\x1b", b"\x1b["):
                        break
                    arrow, pending = pending[:3], pending[3:]
                    offset += {b"\x1b[A": -1, b"\x1b[B": 1}.get(arrow, 0)
                    continue
                key, pending = pending[:1].lower(), pending[1:]
                if key == b"q":
                    return
                if key == b"r":
                    force, next_refresh = True, 0
                offset += {b"j": 1, b"k": -1, b" ": height, b"b": -height}.get(key, 0)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, initial)
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
