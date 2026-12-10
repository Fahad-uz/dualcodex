import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from .accounts import verified_account
from .errors import BusyError, DualCodexError
from .native import KNOWN_VERSION
from .rpc import profile_connection

WINDOWS = {"five_hour": 300, "weekly": 10080}
MANUAL_COOLDOWN = 15
MAX_TIMESTAMP = 4102444800  # 2100-01-01 UTC


def utc_timestamp(value):
    if value is None:
        return None
    return datetime.fromtimestamp(value, UTC).isoformat(timespec="seconds")


def mapping(value):
    return value if isinstance(value, dict) else {}


def safe_string(value):
    return value[:150] if isinstance(value, str) and value.strip() else None


def bounded_number(value, maximum):
    if type(value) in (int, float) and 0 <= value <= maximum and math.isfinite(value):
        return value
    return None


def normalize_usage(account, result):
    by_id = mapping(result.get("rateLimitsByLimitId"))
    legacy = mapping(result.get("rateLimits"))
    bucket = mapping(by_id.get("codex"))
    if not bucket and legacy.get("limitId") in (None, "codex"):
        bucket = legacy
    windows = dict.fromkeys(WINDOWS)
    for metric, duration in WINDOWS.items():
        for key in ("primary", "secondary"):
            candidate = mapping(bucket.get(key))
            if candidate.get("windowDurationMins") != duration:
                continue
            used = bounded_number(candidate.get("usedPercent"), 2**31 - 1)
            reset = bounded_number(candidate.get("resetsAt"), MAX_TIMESTAMP)
            windows[metric] = {
                "used_percent": used,
                "remaining_percent": max(0, 100 - used) if used is not None else None,
                "resets_at": reset,
            }
            break
    credits = mapping(bucket.get("credits"))
    reset_credits = mapping(result.get("rateLimitResetCredits")).get("availableCount")
    return {
        "plan": safe_string(bucket.get("planType"))
        or safe_string(account.get("planType")),
        "windows": windows,
        "credits": {
            "balance": safe_string(credits.get("balance")),
            "has_credits": credits.get("hasCredits")
            if type(credits.get("hasCredits")) is bool
            else None,
            "unlimited": credits.get("unlimited")
            if type(credits.get("unlimited")) is bool
            else None,
        }
        if credits
        else None,
        "available_reset_credits": reset_credits
        if type(reset_credits) is int and reset_credits >= 0
        else None,
    }


class Usage:
    def __init__(self, store, native):
        self.store = store
        self.native = native

    def _snapshot(self, profile, *, compact_read):
        with profile_connection(self.native, profile) as client:
            account = verified_account(client, profile)
            params = {"excludeResetCreditDetails": True} if compact_read else None
            result = client.request("account/rateLimits/read", params)
        return normalize_usage(account, result)

    def _record(self, profile, snapshot, problem, auth, retry_at, now):
        encoded = (
            json.dumps(snapshot, ensure_ascii=True) if snapshot is not None else None
        )
        fetched_at = now if snapshot is not None else None
        with self.store.transaction(write=True) as db:
            db.execute(
                """INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(profile) DO UPDATE SET
                     snapshot=COALESCE(excluded.snapshot, usage.snapshot),
                     fetched_at=COALESCE(excluded.fetched_at, usage.fetched_at),
                     attempted_at=excluded.attempted_at, retry_at=excluded.retry_at,
                     problem=excluded.problem, auth_status=excluded.auth_status,
                     plan=COALESCE(excluded.plan, usage.plan)
                   WHERE excluded.attempted_at >= usage.attempted_at""",
                (
                    profile.id,
                    encoded,
                    fetched_at,
                    now,
                    retry_at,
                    problem,
                    auth,
                    snapshot.get("plan") if snapshot is not None else None,
                ),
            )

    def _refresh(self, profile, *, force, interval, compact_read):
        try:
            with self.native.lock(profile, exclusive=True, ready=True) as (current, _):
                self._refresh_locked(
                    current, force=force, interval=interval, compact_read=compact_read
                )
        except BusyError:
            return "Profile in use. Showing cached usage while its native session runs."
        except DualCodexError as error:
            return str(error)
        return None

    def _refresh_locked(self, profile, *, force, interval, compact_read):
        with self.store.transaction() as db:
            prior = db.execute(
                "SELECT * FROM usage WHERE profile = ?", (profile.id,)
            ).fetchone()
        now = time.time()
        if prior is not None:
            if now < prior["retry_at"]:
                return
            if not force and now < prior["attempted_at"] + interval:
                return
        try:
            snapshot = self._snapshot(profile, compact_read=compact_read)
        except DualCodexError as error:
            now = time.time()
            kind = getattr(error, "kind", "unavailable")
            auth = "needs_attention" if kind == "auth" else "unknown"
            if kind == "rate_limited":
                delay = max(60, interval, getattr(error, "retry_after", None) or 300)
            else:
                delay = MANUAL_COOLDOWN
            self._record(profile, None, str(error), auth, now + delay, now)
        else:
            now = time.time()
            self._record(
                profile, snapshot, None, "connected", now + MANUAL_COOLDOWN, now
            )

    def refresh(self, *, force, interval):
        _, profiles = self.store.inventory()
        ready = [profile for profile in profiles if profile.state == "ready"]
        if not ready:
            return {}
        try:
            _, version = self.native.version()
        except DualCodexError as error:
            return {p.id: str(error) for p in ready}
        with ThreadPoolExecutor(max_workers=min(len(ready), 4)) as executor:
            jobs = {
                profile.id: executor.submit(
                    self._refresh,
                    profile,
                    force=force,
                    interval=interval,
                    compact_read=version >= KNOWN_VERSION,
                )
                for profile in ready
            }
            problems = {}
            for profile_id, job in jobs.items():
                try:
                    problem = job.result()
                except OSError:
                    problem = "Cannot access this profile. Run dualcodex doctor."
                if problem:
                    problems[profile_id] = problem
            return problems

    def view(self, problems=None):
        problems = problems or {}
        now = time.time()
        active, profiles = self.store.inventory()
        rows = self.store.usage_rows()
        max_age = self.store.settings()["stale_after"]
        entries = []
        for profile in profiles:
            row = rows.get(profile.id, {})
            fetched_at = row.get("fetched_at")
            problem = problems.get(profile.id) or row.get("problem")
            snapshot = json.loads(row["snapshot"]) if row.get("snapshot") else {}
            auth = (
                row.get("auth_status", "unchecked")
                if profile.state == "ready"
                else profile.state
            )
            windows = {}
            for key, data in snapshot.get("windows", {}).items():
                if data:
                    reset = data["resets_at"]
                    windows[key] = {
                        **data,
                        "resets_at": utc_timestamp(reset),
                        "seconds_until_reset": max(0, math.ceil(reset - now))
                        if reset is not None
                        else None,
                        "reset_time_passed": reset is not None and reset <= now,
                    }
            status = "unavailable"
            if fetched_at is not None:
                reset_passed = any(
                    window["reset_time_passed"] for window in windows.values()
                )
                status = (
                    "stale"
                    if problem or now - fetched_at >= max_age or reset_passed
                    else "fresh"
                )
            entries.append(
                {
                    "name": profile.name,
                    "active": active == profile.id,
                    "authentication": auth,
                    "plan": snapshot.get("plan") or row.get("plan"),
                    "five_hour": windows.get("five_hour"),
                    "weekly": windows.get("weekly"),
                    "credits": snapshot.get("credits"),
                    "available_reset_credits": snapshot.get("available_reset_credits"),
                    "last_successful_refresh": utc_timestamp(fetched_at),
                    "last_attempt": utc_timestamp(row.get("attempted_at") or None),
                    "retry_after": utc_timestamp(row.get("retry_at"))
                    if row.get("retry_at", 0) > now
                    else None,
                    "usage_status": status,
                    "problem": problem,
                }
            )
        return {
            "active_account": next(
                (item["name"] for item in entries if item["active"]), None
            ),
            "selection": "manual",
            "accounts": entries,
        }
