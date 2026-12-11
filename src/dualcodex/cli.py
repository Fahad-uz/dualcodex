import argparse
import json
import os
import shlex
import shutil
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .errors import DualCodexError

HELP = """DualCodex manages separate ChatGPT sign-ins for Codex CLI.

  dualcodex [CODEX ARGS]          Launch native Codex for the selected account
  dualcodex setup [NAME]          Configure the first account
  dualcodex add NAME              Register another account with official sign-in
  dualcodex login NAME            Reconnect a registered account
  dualcodex accounts              List accounts and the selection
  dualcodex switch NAME           Explicitly change the selected account
  dualcodex rename NAME NEW       Change an account label
  dualcodex remove NAME           Sign out and retire a profile
  dualcodex status                Display selection and configuration
  dualcodex usage                 Show usage for all accounts
  dualcodex sessions              List sessions in the selected profile
  dualcodex resume [CODEX ARGS]    Open the native resume picker or resume a session
  dualcodex checkpoint            Save or inspect a project checkpoint
  dualcodex start [CODEX ARGS]     Forward all arguments to native Codex
  dualcodex start --checkpoint    Review notes and optionally open an empty Codex session
  dualcodex doctor                Diagnose the local setup
  dualcodex config                Read or change wrapper settings
  dualcodex update SOURCE         Install a verified local wrapper build
  dualcodex help [COMMAND]        Show command help

Use dualcodex start --help for the native Codex flags.
"""


def parser(command, description):
    return argparse.ArgumentParser(
        prog=f"dualcodex {command}", description=description, allow_abbrev=False
    )


def integer_between(low, high):
    def parse(value):
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("expected an integer") from None
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(
                f"expected an integer from {low} to {high}"
            )
        return number

    return parse


def template_args(p):
    group = p.add_mutually_exclusive_group()
    group.add_argument(
        "--template", type=Path, help="Review and copy supported display preferences from a native Codex home"
    )
    group.add_argument(
        "--clean", action="store_true", help="Use a fresh native configuration"
    )
    p.add_argument(
        "--device-auth", action="store_true", help="Use the official device-code login"
    )


def definitions(command, args):
    if command in ("setup", "add", "login"):
        p = parser(command, "Sign in with a native Codex installation.")
        if command == "setup":
            p.add_argument("name", nargs="?", default="Main")
        elif command == "add":
            p.add_argument(
                "name",
                nargs="?",
                help="Account name; prompted in an interactive terminal if omitted",
            )
        else:
            p.add_argument("name")
            p.add_argument(
                "--verify",
                action="store_true",
                help="Verify a completed sign-in without starting OAuth again",
            )
        if command != "login":
            p.add_argument(
                "--credentials", choices=("keyring", "file"), default="keyring"
            )
        template_args(p)
    elif command in ("switch", "rename", "remove"):
        p = parser(
            command,
            {
                "switch": "Select a profile.",
                "rename": "Change a profile label.",
                "remove": "Sign out and retain the profile's history on disk.",
            }[command],
        )
        p.add_argument("name")
        if command == "rename":
            p.add_argument("new_name")
        if command == "remove":
            p.add_argument(
                "--clear-active",
                action="store_true",
                help="Explicitly clear selection if removing the active account",
            )
            p.add_argument(
                "--yes", action="store_true", help="Confirm sign-out and removal"
            )
    elif command in ("accounts", "status", "doctor"):
        p = parser(
            command,
            {
                "accounts": "List profiles.",
                "status": "Show the current selection.",
                "doctor": "Check the local Codex installation and saved sign-ins.",
            }[command],
        )
        p.add_argument("--json", action="store_true")
        if command == "accounts":
            p.add_argument(
                "--all",
                action="store_true",
                help="Include retired profiles and their history directories",
            )
    elif command == "usage":
        p = parser(
            command, "Display official usage information for registered accounts."
        )
        p.add_argument(
            "--refresh",
            action="store_true",
            help="Refresh even if the cache is recent, subject to backoff",
        )
        p.add_argument(
            "--watch", action="store_true", help="Keep refreshing until interrupted"
        )
        p.add_argument(
            "--interval",
            type=integer_between(60, 86400),
            help="Poll interval in seconds",
        )
        p.add_argument(
            "--json", action="store_true", help="Emit JSON, or JSON Lines with --watch"
        )
        p.add_argument(
            "--plain",
            action="store_true",
            help="Disable colors and interactive drawing",
        )
    elif command == "sessions":
        p = parser(command, "List sessions authorized for the selected profile.")
        p.add_argument("--cwd", type=Path, help="Show sessions in this directory")
        p.add_argument("--archived", action="store_true")
        p.add_argument(
            "--all-sources",
            action="store_true",
            help="Include noninteractive and subagent sessions",
        )
        p.add_argument("--limit", type=integer_between(1, 100), default=25)
        p.add_argument("--cursor", help="Fetch the next page with its opaque cursor")
        p.add_argument("--json", action="store_true")
    elif command == "checkpoint":
        p = parser(
            "checkpoint",
            "Save or inspect project context. With no action, save a checkpoint.",
        )
        sub = p.add_subparsers(dest="action", required=True)
        save = sub.add_parser(
            "save", help="Save a private JSON checkpoint", allow_abbrev=False
        )
        save.add_argument(
            "--output", type=Path, help="Create a checkpoint at this path"
        )
        save.add_argument("--name", help="Project name")
        save.add_argument("--cwd", type=Path, help="Project working directory")
        save.add_argument(
            "--notes", type=Path, help="UTF-8 notes or JSON with the documented fields"
        )
        save.add_argument(
            "--session", help="Copy metadata from this native session UUID"
        )
        save.add_argument(
            "--turns",
            type=integer_between(0, 10),
            default=0,
            help="Copy text from up to this many recent turns",
        )
        save.add_argument(
            "--from-native", type=Path, help="Read from this standalone Codex home"
        )
        save.add_argument(
            "--archived", action="store_true", help="Look up an archived native session"
        )
        save.add_argument(
            "--include-instructions",
            action="store_true",
            help="Copy project AGENTS.md excerpts",
        )
        show = sub.add_parser(
            "show",
            help="Review what would be passed to a new session",
            allow_abbrev=False,
        )
        show.add_argument("path", type=Path)
        if not args or args[0] not in ("save", "show", "--help", "-h"):
            args = ["save", *args]
    elif command == "config":
        p = parser(command, "View or configure DualCodex settings.")
        binary = p.add_mutually_exclusive_group()
        binary.add_argument(
            "--codex", type=Path, help="Use this native Codex executable"
        )
        binary.add_argument(
            "--reset-codex", action="store_true", help="Find Codex on PATH"
        )
        p.add_argument(
            "--interval",
            type=integer_between(60, 86400),
            help="Set watch interval in seconds",
        )
        p.add_argument(
            "--stale-after",
            type=integer_between(60, 604800),
            help="Set cache age limit in seconds",
        )
        p.add_argument(
            "--backup",
            type=Path,
            nargs="?",
            const=Path("."),
            help="Create a private DB backup",
        )
        p.add_argument("--json", action="store_true")
    elif command == "update":
        p = parser(command, "Install a verified local wrapper build through uv.")
        p.add_argument("source", type=Path, help="Trusted source checkout or local wheel")
        p.add_argument("--sha256", help="Verified SHA-256 digest, required for a wheel")
    else:
        raise DualCodexError(
            f"No wrapper command named {command!r}. See dualcodex help."
        )
    return p.parse_args(args)


WRAPPER_COMMANDS = {
    "setup",
    "add",
    "login",
    "accounts",
    "switch",
    "rename",
    "remove",
    "status",
    "usage",
    "sessions",
    "checkpoint",
    "doctor",
    "config",
    "update",
}


def confirm(message, *, approved):
    if approved:
        return
    if not sys.stdin.isatty():
        raise DualCodexError("Run interactively or pass the explicit approval flag.")
    if input(f"{message} [y/N] ").strip().casefold() not in {"y", "yes"}:
        raise DualCodexError("Cancelled.")


def review_template(options):
    if options.template is None:
        return None
    from .accounts import template_preferences

    if not sys.stdin.isatty():
        raise DualCodexError("Review template preferences in an interactive terminal.")
    preferences = template_preferences(options.template)
    if not preferences:
        raise DualCodexError("The template has no supported display preferences. Use --clean.")
    print(json.dumps({"tui": preferences}, indent=2), flush=True)
    confirm("Copy these display preferences into the profile?", approved=False)
    return preferences


def emit(value, json_output):
    from .presentation import terminal_text

    if json_output:
        print(json.dumps(value, ensure_ascii=True, indent=2))
    else:
        for key, item in value.items():
            label = key.replace("_", " ").capitalize()
            print(
                f"{label}  {terminal_text(item if item is not None else 'Unavailable')}"
            )


def account_commands(command, options, store, native):
    from .accounts import Accounts, READY_MARKER

    accounts = Accounts(store, native)
    if command in ("setup", "add"):
        if command == "setup" and store.inventory()[1]:
            raise DualCodexError(
                "DualCodex already has account records. Use dualcodex add or dualcodex login."
            )
        name = options.name
        if name is None:
            if not sys.stdin.isatty():
                raise DualCodexError("Supply an account name with dualcodex add NAME.")
            name = input("Account name: ").strip()
        accounts.add(
            name,
            options.credentials,
            review_template(options),
            device=options.device_auth,
        )
        if command == "setup":
            print(f"To select this account, run dualcodex switch {shlex.quote(name)}")
    elif command == "login":
        profile = store.find(options.name)
        if options.template and (store.home(profile) / READY_MARKER).is_file():
            raise DualCodexError("This profile is already provisioned. Edit its own display settings.")
        accounts.login(
            profile,
            review_template(options),
            device=options.device_auth,
            verify=options.verify,
        )
    elif command == "switch":
        accounts.switch(options.name)
    elif command == "rename":
        accounts.rename(options.name, options.new_name)
    elif command == "remove":
        profile = store.find(options.name)
        confirm(f"Sign out and remove {profile.name}?", approved=options.yes)
        accounts.remove(profile, clear_active=options.clear_active)


def report_commands(command, options, store, native):
    from .native import KNOWN_VERSION
    from .presentation import terminal_text

    active, profiles = store.inventory(include_removed=getattr(options, "all", False))
    selected = next(
        (profile.name for profile in profiles if profile.id == active), None
    )
    items = [
        {
            "name": p.name,
            "active": p.id == active,
            "state": p.state,
            "credentials": p.backend,
            "home": str(store.home(p)),
        }
        for p in profiles
    ]
    if command == "accounts":
        if options.json:
            emit(items, True)
        elif not items:
            print("No accounts. Run dualcodex setup.")
        else:
            for item in items:
                marker = "*" if item["active"] else " "
                print(
                    f"{marker} {item['name']}  {item['state']}  {item['credentials']}  {terminal_text(item['home'])}"
                )
        return
    settings = store.settings()
    result = {
        "active_account": selected,
        "selection": "manual",
        "data_directory": str(store.root),
        "codex_executable": settings["codex_path"] or shutil.which("codex"),
    }
    if command == "status":
        selected_item = next((item for item in items if item["active"]), None)
        result["registered_accounts"] = len(items)
        result["selected_profile_state"] = (
            selected_item["state"] if selected_item else None
        )
        result["selected_profile_home"] = (
            selected_item["home"] if selected_item else None
        )
        result["version"] = __version__
        emit(result, options.json)
        return
    try:
        version, current = native.version()
    except DualCodexError as error:
        result["codex_problem"] = str(error)
        current, version = None, None
    result["codex_version"] = version
    result["compatibility"] = (
        "Verified native version"
        if current == KNOWN_VERSION
        else "App Server features will be checked at runtime"
        if current
        else "Codex unavailable"
    )
    for profile, item in zip(profiles, items):
        item["stored_authentication"] = (
            native.auth_status(profile) if profile.state == "ready" else profile.state
        )
        if profile.backend == "file":
            path = store.home(profile) / "auth.json"
            item["auth_file_permissions"] = (
                oct(path.stat().st_mode & 0o777) if path.is_file() else None
            )
    if options.json:
        result["profiles"] = items
        emit(result, True)
    else:
        emit(result, False)
        for item in items:
            print(
                f"{item['name']}  {item['stored_authentication']}  {item['credentials']}"
            )
            if item.get("auth_file_permissions") not in (None, "0o600", "0o400"):
                print("  Restrict the native auth file to mode 0600.")
        print("For a live usage check, run dualcodex usage --refresh.")
    return 0 if current else 1


def configure(options, store):
    from .update import backup_path

    settings = {}
    if options.codex:
        path = options.codex.expanduser().absolute()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise DualCodexError("Choose an executable native Codex CLI path.")
        settings["codex_path"] = str(path)
    if options.reset_codex:
        settings["codex_path"] = None
    if options.interval is not None:
        settings["interval"] = options.interval
    if options.stale_after is not None:
        settings["stale_after"] = options.stale_after
    if settings:
        with store.transaction(write=True) as db:
            for key, value in settings.items():
                db.execute(f"UPDATE settings SET {key} = ?", (value,))
    result = store.settings()
    result.pop("active")
    result.pop("singleton")
    if options.backup is not None:
        path = (
            backup_path(store)
            if options.backup == Path(".")
            else options.backup.expanduser().absolute()
        )
        store.backup(path)
        result["backup"] = str(path)
    emit(result, options.json)


def dashboard_command(options, store, native):
    from .dashboard import print_report, watch
    from .usage import Usage

    usage = Usage(store, native)
    interval = options.interval or store.settings()["interval"]
    if options.watch:
        watch(
            usage,
            interval,
            json_output=options.json,
            plain=options.plain,
            force=options.refresh,
        )
    else:
        problems = (
            usage.refresh(force=True, interval=interval) if options.refresh else {}
        )
        print_report(
            usage.view(problems), json_output=options.json, plain=options.plain
        )


def session_command(options, store, native):
    from .accounts import verified_account
    from .continuity import list_threads
    from .presentation import terminal_text
    from .rpc import profile_connection

    profile = store.selected()
    with (
        native.lock(profile, exclusive=True, ready=True) as (current, _),
        profile_connection(native, current) as client,
    ):
        verified_account(client, current)
        sessions = list_threads(
            client,
            cwd=options.cwd.resolve() if options.cwd else None,
            archived=options.archived,
            limit=options.limit,
            cursor=options.cursor,
            all_sources=options.all_sources,
        )
    if options.json:
        emit(sessions, True)
        return
    if not sessions["sessions"]:
        print("No sessions matched the selected profile and filters.")
    for item in sessions["sessions"]:
        print(
            f"{terminal_text(item['id'])}  {terminal_text(item['title'] or 'Untitled')}"
        )
        if item["cwd"]:
            print(f"  {terminal_text(item['cwd'])}")
    if sessions["next_cursor"]:
        print(f"Next cursor  {terminal_text(sessions['next_cursor'])}")


def checkpoint_command(options, store, native):
    from .continuity import load_checkpoint, review_text, save_checkpoint
    from .presentation import terminal_text

    if options.action == "show":
        checkpoint = load_checkpoint(options.path)
        print(f"Working directory  {terminal_text(checkpoint['working_directory'])}\n")
        print(
            "\n".join(
                terminal_text(line) for line in review_text(checkpoint).splitlines()
            )
        )
        return
    if (
        options.turns or options.from_native or options.archived
    ) and not options.session:
        raise DualCodexError("--turns, --from-native and --archived require --session.")
    path = save_checkpoint(
        store,
        native,
        destination=options.output,
        name=options.name,
        cwd=options.cwd,
        notes=options.notes,
        session=options.session,
        source_home=options.from_native,
        turns=options.turns,
        include_instructions=options.include_instructions,
        archived=options.archived,
    )
    print(f"Saved checkpoint at {terminal_text(path)}")


def review_checkpoint(args, store, native):
    from .accounts import verified_account
    from .continuity import load_checkpoint, review_text
    from .presentation import terminal_text
    from .rpc import profile_connection

    p = parser("start --checkpoint", "Review a project checkpoint locally.")
    p.add_argument("path", type=Path)
    p.add_argument("--approve", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--cd", type=Path, help="Independently choose the intended project directory")
    p.add_argument("--open", action="store_true", help="Ask before opening an empty native session")
    options = p.parse_args(args)
    if options.approve:
        raise DualCodexError("Automatic checkpoint submission is unavailable. Review locally with --cd DIR.")
    if options.open and not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise DualCodexError("--open requires an interactive terminal. Omit it for local review in a script.")
    if options.cd is None:
        raise DualCodexError("Choose the intended project directory with --cd DIR.")
    cwd = options.cd.expanduser().resolve()
    if not cwd.is_dir():
        raise DualCodexError("Supply an existing project directory with --cd DIR.")

    profile = store.selected()
    with (
        native.lock(profile, exclusive=True, ready=True) as (current, _),
        profile_connection(native, current) as client,
    ):
        verified_account(client, current)

    source = load_checkpoint(options.path)
    print(f"Local review for {current.name} in {terminal_text(cwd)}")
    print("Check the workspace in native Codex before manually sharing an authorized summary.")
    lines = review_text(source, notes_only=True).splitlines()
    print("\n".join(terminal_text(line) for line in lines))
    if options.open:
        answer = input("\nOpen an empty Codex session in this directory? [y/N] ")
        if answer.strip().lower() in {"y", "yes"}:
            native.launch(current, [], cwd=cwd, action="Opening an empty Codex session")


def dispatch(argv):
    if not argv or argv[0] not in WRAPPER_COMMANDS | {
        "start",
        "resume",
        "help",
        "-h",
        "--help",
        "--version",
        "-V",
    }:
        command, args = "start", argv
    else:
        command, args = argv[0], argv[1:]
    if command in ("--version", "-V"):
        print(f"dualcodex {__version__}")
        return
    if command in ("help", "-h", "--help"):
        if not args:
            print(HELP, end="")
            return
        if len(args) != 1:
            raise DualCodexError("Use dualcodex help [COMMAND].")
        return dispatch([args[0], "--help"])
    if command == "start" and args == ["--checkpoint"]:
        args.append("--help")
    options = definitions(command, args) if command in WRAPPER_COMMANDS else None

    if os.name != "posix":
        raise DualCodexError(
            "DualCodex requires macOS or Linux. On Windows, use a WSL Linux installation."
        )
    from .native import Native
    from .storage import Store, data_root

    launch_umask = os.umask(0o077)
    root = data_root()
    standalone_home = (Path.home() / ".codex").resolve()
    original_home = (
        Path(os.environ.get("CODEX_HOME") or standalone_home).expanduser().resolve()
    )
    if any(
        root.resolve().is_relative_to(home) for home in (standalone_home, original_home)
    ):
        raise DualCodexError(
            "Choose a DualCodex directory outside the standalone Codex home."
        )
    store = Store(root)
    native = Native(store, launch_umask=launch_umask)
    if command == "start" and args[:1] == ["--checkpoint"]:
        return review_checkpoint(args[1:], store, native)
    if command in ("start", "resume"):
        forwarded = ["resume", *args] if command == "resume" else args
        if args in (["--help"], ["-h"], ["--version"], ["-V"]):
            executable = native.binary()
            os.umask(launch_umask)
            os.execve(executable, [executable, *forwarded], native.env(store.work))
        native.launch(
            store.selected(),
            forwarded,
            action="Resuming a native Codex session" if command == "resume" else None,
        )
    elif command in ("setup", "add", "login", "switch", "rename", "remove"):
        account_commands(command, options, store, native)
    elif command in ("accounts", "status", "doctor"):
        return report_commands(command, options, store, native)
    elif command == "usage":
        dashboard_command(options, store, native)
    elif command == "sessions":
        session_command(options, store, native)
    elif command == "checkpoint":
        checkpoint_command(options, store, native)
    elif command == "config":
        configure(options, store)
    elif command == "update":
        from .update import update

        update(store, options.source, expected_digest=options.sha256)


def main():
    from .presentation import terminal_text

    try:
        return dispatch(sys.argv[1:])
    except (KeyboardInterrupt, EOFError):
        return 130
    except BrokenPipeError:
        return 0
    except (DualCodexError, OSError, sqlite3.Error) as error:
        print(f"dualcodex: {terminal_text(error)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
