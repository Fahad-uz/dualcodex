"""Process-level Codex fixture. This file never contacts OpenAI."""

import json
import os
import sys
import time
from pathlib import Path

SESSION_ID = "bcd03d0f-62aa-4e6e-ad7e-33f0c1dbc829"


def log(value):
    with Path(os.environ["DUAL_TEST_TRACE"]).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(value) + "\n")


def main():
    args = sys.argv[1:]
    if args == ["--version"]:
        print("codex-cli 0.174.0")
        return 0
    home = Path(os.environ["CODEX_HOME"])
    credential = home / ".mock-identity"
    account = credential.read_text() if credential.is_file() else None
    if args[:1] == ["login"]:
        if args[1:] == ["status"]:
            print(
                "Logged in using ChatGPT" if account else "Not logged in",
                file=sys.stderr,
            )
            return 0 if account else 1
        if os.getenv("DUAL_TEST_LOGIN_FAIL"):
            return 1
        credential.write_text(os.environ.get("DUAL_TEST_ACCOUNT", "main"))
        return 0
    if args == ["logout"]:
        if os.getenv("DUAL_TEST_LOGOUT_FAIL"):
            return 1
        credential.unlink(missing_ok=True)
        return 0
    if args[:1] != ["app-server"]:
        log(
            {
                "launch": args,
                "cwd": os.getcwd(),
                "home": str(home),
                "credential_env": "CODEX_ACCESS_TOKEN" in os.environ,
                "stdin_is_tty": sys.stdin.isatty(),
                "stdout_is_tty": sys.stdout.isatty(),
            }
        )
        if args == ["pty-test"]:
            print("TTY READY", flush=True)
            print("INPUT " + input(), flush=True)
            input()
        if args == ["hold"]:
            time.sleep(30)
        return 17
    mode_path = home / ".mock-mode"
    mode = mode_path.read_text() if mode_path.is_file() else ""
    for line in sys.stdin:
        request = json.loads(line)
        method = request["method"]
        if "id" not in request:
            continue
        log({"request": method, "home": str(home), "params": request.get("params")})
        result = {}
        error = None
        if method == "account/read":
            info = (
                {
                    "type": "chatgpt",
                    "planType": "plus",
                    "email": account + "@example.test",
                }
                if account
                else None
            )
            result = {"account": info, "userId": account}
        elif method == "account/rateLimits/read":
            if mode == "network":
                error = {
                    "code": -32603,
                    "message": "request failed with dummy-sensitive-value",
                }
            elif mode == "expired":
                error = {
                    "code": -32603,
                    "message": "401 Unauthorized dummy-sensitive-value",
                }
            elif mode == "rate":
                error = {"code": 429, "message": "429 retry-after: 600"}
            elif mode == "unsupported":
                error = {"code": -32601, "message": "method not found"}
            elif mode == "unavailable":
                result = {
                    "rateLimits": {
                        "primary": {"usedPercent": 90, "windowDurationMins": 15}
                    }
                }
            else:
                spent = 60 if account == "main" else 10
                bucket = {
                    "planType": "plus",
                    "primary": {
                        "usedPercent": spent,
                        "windowDurationMins": 300,
                        "resetsAt": time.time() + 500,
                    },
                    "secondary": {
                        "usedPercent": 20,
                        "windowDurationMins": 10080,
                        "resetsAt": time.time() + 9000,
                    },
                    "credits": {
                        "balance": "12.50",
                        "hasCredits": True,
                        "unlimited": False,
                    },
                }
                result = {
                    "rateLimitsByLimitId": {
                        "codex": bucket,
                        "other": {"primary": {"usedPercent": 2}},
                    },
                    "rateLimitResetCredits": {"availableCount": 0},
                }
        elif method == "thread/list":
            params = request["params"]
            assert params["currentAccountOnly"] is True
            result = {
                "data": [
                    {
                        "id": SESSION_ID,
                        "name": "Fixture thread",
                        "cwd": os.environ["DUAL_TEST_PROJECT"],
                    }
                ],
                "nextCursor": None,
            }
        elif method == "thread/read":
            result = {
                "thread": {
                    "id": SESSION_ID,
                    "name": "Fixture thread",
                    "cwd": os.environ["DUAL_TEST_PROJECT"],
                }
            }
        elif method == "thread/turns/list":
            result = {
                "data": [
                    {
                        "items": [
                            {
                                "type": "userMessage",
                                "content": [
                                    {"type": "text", "text": "Build a project."}
                                ],
                            },
                            {
                                "type": "commandExecution",
                                "aggregatedOutput": "dummy-sensitive-value",
                            },
                            {
                                "type": "agentMessage",
                                "text": "Implemented the project skeleton.",
                            },
                        ]
                    }
                ]
            }
        elif method != "initialize":
            error = {"code": -32601, "message": "method not found"}
        reply = {"error": error} if error else {"result": result}
        print(json.dumps({"id": request["id"], **reply}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
