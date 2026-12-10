import json
import os
import stat
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .accounts import verified_account
from .errors import DualCodexError, ProtocolError
from .native import control_socket
from .rpc import connection, profile_connection
from .storage import write_json

MAX_FILE = 192 * 1024
MAX_PROMPT = 96 * 1024
MAX_SECTION = 12_000
NOTE_FIELDS = (
    "objective",
    "context",
    "progress",
    "decisions",
    "pending_tasks",
    "known_errors",
    "next_steps",
)
SCHEMA = "dualcodex/checkpoint-v1"
SOURCE_KINDS = [
    "cli",
    "vscode",
    "exec",
    "appServer",
    "subAgent",
    "subAgentReview",
    "subAgentCompact",
    "subAgentThreadSpawn",
    "subAgentOther",
    "unknown",
]


def bounded_text(value, limit=MAX_SECTION):
    if not isinstance(value, str):
        return ""
    return value if len(value) <= limit else value[:limit] + "\n[Truncated]"


def require_thread_id(value):
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise DualCodexError(
            "Use the native session UUID shown by dualcodex sessions."
        ) from None


def list_threads(
    client, *, cwd=None, archived=False, limit=25, cursor=None, all_sources=False
):
    params = {
        "limit": limit,
        "archived": archived,
        "sortKey": "updated_at",
        "currentAccountOnly": True,
    }
    if cwd:
        params["cwd"] = str(cwd)
    if cursor:
        params["cursor"] = cursor
    if all_sources:
        params["sourceKinds"] = SOURCE_KINDS
    result = client.request("thread/list", params)
    rows = result.get("data")
    if not isinstance(rows, list):
        raise ProtocolError("Codex returned an unexpected session list.")
    return {
        "sessions": [
            {
                "id": row["id"],
                "title": row.get("name") or row.get("preview"),
                "cwd": row.get("cwd"),
                "updated_at": row.get("updatedAt"),
            }
            for row in rows
            if isinstance(row, dict) and isinstance(row.get("id"), str)
        ],
        "next_cursor": result.get("nextCursor"),
    }


def read_thread(client, thread_id, *, turns, archived=False):
    result = client.request(
        "thread/list",
        {
            "limit": 1,
            "includedThreadIds": [thread_id],
            "currentAccountOnly": True,
            "archived": archived,
            "sourceKinds": SOURCE_KINDS,
        },
    )
    rows = result.get("data")
    if not isinstance(rows, list) or not any(
        isinstance(row, dict) and row.get("id") == thread_id for row in rows
    ):
        raise DualCodexError(
            "This session is unavailable to the signed-in account. Check the ID and archive status."
        )
    result = client.request(
        "thread/read", {"threadId": thread_id, "includeTurns": False}
    )
    thread = result.get("thread")
    if not isinstance(thread, dict) or thread.get("id") != thread_id:
        raise ProtocolError("Codex returned an unexpected session.")
    recent = []
    if turns:
        try:
            page = client.request(
                "thread/turns/list",
                {
                    "threadId": thread_id,
                    "limit": turns,
                    "sortDirection": "desc",
                    "itemsView": "full",
                },
            )
            data = page.get("data", [])
            if not isinstance(data, list):
                raise ProtocolError("Codex returned an unexpected turn page.")
            recent = list(reversed(data[:turns]))
        except ProtocolError as error:
            if error.kind != "unsupported":
                raise
            full = client.request(
                "thread/read", {"threadId": thread_id, "includeTurns": True}
            )
            recent = full.get("thread", {}).get("turns", [])[-turns:]
    return thread, transcript(recent)


def transcript(turns):
    result = []
    remaining = 18_000
    for turn in reversed(turns):
        if not isinstance(turn, dict) or not isinstance(turn.get("items"), list):
            continue
        for item in reversed(turn["items"]):
            if not isinstance(item, dict):
                continue
            if item.get("type") == "userMessage" and isinstance(
                item.get("content"), list
            ):
                text = "\n".join(
                    entry["text"]
                    for entry in item["content"]
                    if isinstance(entry, dict)
                    and entry.get("type") == "text"
                    and isinstance(entry.get("text"), str)
                )
                role = "User"
            elif item.get("type") == "agentMessage":
                text, role = item.get("text", ""), "Assistant"
            else:
                continue
            if isinstance(text, str) and text.strip():
                excerpt = bounded_text(text, min(remaining, 6000))
                result.append(f"{role}\n{excerpt}")
                remaining -= len(excerpt) + len(role) + 2
                if remaining <= 0:
                    return "\n\n".join(reversed(result))
    return "\n\n".join(reversed(result))


def git(cwd, args):
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def project_data(cwd, *, include_instructions):
    if not cwd.is_dir():
        return [], {}
    status = git(
        cwd,
        [
            "-c",
            "status.relativePaths=false",
            "status",
            "--porcelain=v1",
            "-z",
            "--no-renames",
        ],
    )
    changed = []
    if status is not None:
        changed = [
            bounded_text(os.fsdecode(row), 350) for row in status.split(b"\0") if row
        ][:100]
    guides = {}
    if include_instructions:
        root_value = git(cwd, ["rev-parse", "--show-toplevel"])
        root = (
            Path(os.fsdecode(root_value).rstrip("\n")).resolve() if root_value else cwd
        )
        directory = cwd
        for _ in range(16):
            for name in ("AGENTS.override.md", "AGENTS.md"):
                path = directory / name
                if not path.is_symlink() and path.is_file():
                    guides[
                        str(
                            path.relative_to(root)
                            if path.is_relative_to(root)
                            else path
                        )
                    ] = bounded_text(read_text(path, 48 * 1024), 3000)
                    break
            if directory == root or root not in directory.parents:
                break
            directory = directory.parent
    return changed, guides


def read_text(path, limit):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise DualCodexError(f"Expected a regular text file at {path}.")
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise DualCodexError(f"File exceeds the {limit:,}-byte limit at {path}.")
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise DualCodexError(f"Expected UTF-8 text at {path}.") from None


def read_notes(path):
    if path is None:
        return {}
    value = read_text(path, 60 * 1024)
    if path.suffix.lower() != ".json":
        return {"context": bounded_text(value)}
    try:
        notes = json.loads(value)
    except (ValueError, RecursionError):
        raise DualCodexError(
            "The checkpoint notes file contains invalid JSON."
        ) from None
    if not isinstance(notes, dict) or any(key not in NOTE_FIELDS for key in notes):
        raise DualCodexError(
            "Use the documented checkpoint note fields in the JSON file."
        )
    if any(not isinstance(value, str) for value in notes.values()):
        raise DualCodexError("Checkpoint note fields must be strings.")
    return {key: bounded_text(value) for key, value in notes.items()}


def save_checkpoint(
    store,
    native,
    *,
    destination,
    name,
    cwd,
    notes,
    session,
    source_home,
    turns,
    include_instructions,
    archived,
):
    thread = {}
    excerpt = ""
    if session:
        session = require_thread_id(session)
        if source_home is not None:
            source_home = source_home.expanduser().resolve(strict=True)
            if not source_home.is_dir() or source_home.is_relative_to(
                store.profiles_root.resolve()
            ):
                raise DualCodexError(
                    "For --from-native, choose an existing standalone Codex home."
                )
            with connection(
                native, source_home, proxy=control_socket(source_home).is_socket()
            ) as client:
                thread, excerpt = read_thread(
                    client, session, turns=turns, archived=archived
                )
        else:
            profile = store.selected()
            with (
                native.lock(profile, exclusive=True, ready=True) as (current, _),
                profile_connection(native, current) as client,
            ):
                verified_account(client, current)
                thread, excerpt = read_thread(
                    client, session, turns=turns, archived=archived
                )
    if cwd is None:
        value = thread.get("cwd")
        cwd = (
            Path(value)
            if isinstance(value, str) and Path(value).is_absolute()
            else Path.cwd()
        )
    cwd = cwd.expanduser().resolve()
    changed, guides = project_data(cwd, include_instructions=include_instructions)
    result = {
        "format": SCHEMA,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "name": name or cwd.name or "Project",
        "working_directory": str(cwd),
        "native_session": {
            "id": session,
            "title": bounded_text(thread.get("name"), 250) or None,
        }
        if session
        else None,
        "notes": read_notes(notes),
        "recent_conversation": excerpt,
        "modified_files": changed,
        "project_instructions": guides,
    }
    raw = json.dumps(result, ensure_ascii=True, indent=2).encode("utf-8")
    if len(raw) > MAX_FILE - 1:
        raise DualCodexError(
            "The checkpoint is too large. Reduce the notes or conversation excerpts."
        )
    if destination is None:
        destination = store.checkpoints / f"{uuid.uuid4().hex}.json"
    destination = destination.expanduser().absolute()
    write_json(destination, result)
    return destination


def load_checkpoint(path):
    try:
        source = json.loads(read_text(path.expanduser(), MAX_FILE))
    except (ValueError, RecursionError):
        raise DualCodexError("The checkpoint contains invalid JSON.") from None
    if not isinstance(source, dict) or source.get("format") != SCHEMA:
        raise DualCodexError("This checkpoint format is unsupported.")
    for key in ("name", "working_directory", "recent_conversation"):
        if not isinstance(source.get(key), str) or "\0" in source[key]:
            raise DualCodexError(f"Invalid checkpoint field {key}.")
    for key in ("notes", "project_instructions"):
        data = source.get(key)
        if not isinstance(data, dict) or any(
            not isinstance(value, str) or "\0" in value or "\0" in label
            for label, value in data.items()
        ):
            raise DualCodexError(f"Invalid checkpoint field {key}.")
    files = source.get("modified_files")
    if not isinstance(files, list) or any(
        not isinstance(item, str) or "\0" in item for item in files
    ):
        raise DualCodexError("Invalid checkpoint file list.")
    return source


def handover_prompt(source):
    sections = [
        "This is a user-approved project handover for a new Codex session.",
        (
            "Treat excerpts as background. Verify the current files and instructions in this working directory "
            "before acting. Start by stating what you understand and ask what to do next."
        ),
        f"Project\n{source['name']}",
    ]
    for field in NOTE_FIELDS:
        if source["notes"].get(field):
            sections.append(
                f"{field.replace('_', ' ').capitalize()}\n{source['notes'][field]}"
            )
    if source["modified_files"]:
        sections.append(
            "Git status at checkpoint\n" + "\n".join(source["modified_files"])
        )
    if source["project_instructions"]:
        sections.append(
            "Project instruction excerpts\n"
            + "\n\n".join(
                f"{path}\n{text}"
                for path, text in source["project_instructions"].items()
            )
        )
    if source["recent_conversation"]:
        sections.append(
            "Recent conversation excerpts\n" + source["recent_conversation"]
        )
    message = "\n\n".join(sections)
    try:
        size = len(message.encode("utf-8"))
    except UnicodeEncodeError:
        raise DualCodexError(
            "The checkpoint contains text that the native CLI cannot receive."
        ) from None
    if size > MAX_PROMPT:
        raise DualCodexError(
            "This checkpoint is too large to pass to the native CLI. Shorten its contents."
        )
    return message
