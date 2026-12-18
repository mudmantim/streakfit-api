"""Shared HTTP client and pass/fail recorder for the verification suite.

Standard library only -- no pip install needed to run any module in this
package or scripts/verify_all.py.
"""
import argparse
import datetime
import json
import os
import sys
import urllib.error
import urllib.request

# ── QA account provenance (PR #23 round 6, review D-R5-3) ─────────────────────
# Sign-up reserves the qa_smoke_ prefix. The tooling registers such accounts
# by sending QA_PROVISIONING_HEADER: STREAKFIT_QA_PROVISIONING_SECRET (which
# the server must also have) for a run over HTTP, or the server process's own
# token for an in-process run (WsgiClient). Every account it creates is then
# recorded, (id, username), in the provenance LEDGER -- the only thing
# scripts/cleanup_qa_smoke.py accepts as proof that an account is disposable.
QA_PREFIX = "qa_smoke_"
QA_PROVISIONING_HEADER = "X-StreakFit-QA-Provisioning"
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_QA_LEDGER = os.path.join(_REPO_ROOT, "instance", "qa_provenance.jsonl")


def qa_ledger_path():
    return os.environ.get("STREAKFIT_QA_LEDGER") or DEFAULT_QA_LEDGER


def _is_qa_register(method, path, body):
    return (method.upper() == "POST" and path.split("?")[0] == "/api/register"
            and isinstance(body, dict)
            and str(body.get("username") or "").startswith(QA_PREFIX))


def record_qa_account(target, username, user_id):
    """Append one provenance record. Never raises: a run must not fail
    because the ledger could not be written (the account then simply has no
    provenance and the cleanup keeps it -- the safe direction)."""
    if not isinstance(user_id, int) or not str(username).startswith(QA_PREFIX):
        return False
    try:
        path = qa_ledger_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "user_id": user_id, "username": username, "target": target,
                "recorded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }) + "\n")
        return True
    except OSError:
        return False

# There is deliberately no default target. Every module WRITES (throwaway
# qa_smoke_* accounts, a disposable team), and until 2026-10-15 a forgotten
# --base-url during staging work silently landed on production (security
# review P4). Production is one explicit argument away: https://streakfit.pro
PRODUCTION_BASE_URL = "https://streakfit.pro"
NO_TARGET_MESSAGE = (
    "no target given: name it explicitly, e.g.\n"
    "  python scripts/verify_all.py --base-url http://localhost:5000\n"
    f"  python scripts/verify_all.py --base-url {PRODUCTION_BASE_URL}\n"
    "(or set SMOKE_BASE_URL). There is no default target."
)


# Operator-only diagnostics (since 2026-12-18 they need X-Admin-Secret).
# The suite sends a secret ONLY to these two paths, and only if one was given:
# over HTTP from STREAKFIT_VERIFY_ADMIN_SECRET (never hardcoded); in process,
# the server's own ADMIN_SECRET.
OPERATOR_DIAGNOSTIC_PATHS = ("/api/verification/self", "/api/build-identity")


def _operator_header(path, secret):
    if secret and path.split("?", 1)[0] in OPERATOR_DIAGNOSTIC_PATHS:
        return {"X-Admin-Secret": secret}
    return {}


class ApiClient:
    """Thin JSON/HTTP wrapper over urllib."""

    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")

    def request(self, method, path, token=None, body=None, raw_body=None,
                content_type=None, text=False, chunked=False):
        """`raw_body` + `content_type` send bytes as-is (multipart photo upload).
        `chunked=True` sends `raw_body` with Transfer-Encoding: chunked and no
        Content-Length (urllib does this for an iterable body) -- the framing
        the body-size boundary must hold for (D64).
        Without them the call is JSON, exactly as every existing module uses it.

        `text=True` returns the decoded response body as a string instead of
        parsed JSON. Needed to check a SERVED PAGE rather than an API payload
        -- the moderation module reads index.html to prove the appeals row is
        actually in the markup. The non-JSON fallback below truncates at 200
        characters, which is fine for a photo's magic bytes and useless for
        finding an element in a page."""
        url = self.base_url + path
        headers = {"Content-Type": content_type or "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        headers.update(_operator_header(path, os.environ.get("STREAKFIT_VERIFY_ADMIN_SECRET")))
        qa_register = _is_qa_register(method, path, body)
        if qa_register and os.environ.get("STREAKFIT_QA_PROVISIONING_SECRET"):
            headers[QA_PROVISIONING_HEADER] = os.environ["STREAKFIT_QA_PROVISIONING_SECRET"]
        if raw_body is not None:
            data = raw_body
            if chunked:
                data = iter([raw_body[i:i + 65536] for i in range(0, len(raw_body), 65536)])
        else:
            data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                status = resp.status
                raw = resp.read()
        except urllib.error.HTTPError as e:
            status = e.code
            raw = e.read()
        except urllib.error.URLError as e:
            raise RuntimeError(f"network error calling {method} {path}: {e}") from e

        if text:
            return status, raw.decode("utf-8", errors="replace")
        if not raw:
            return status, {}
        try:
            parsed = json.loads(raw)
            if qa_register and status == 201 and isinstance(parsed, dict):
                record_qa_account(self.base_url, body["username"], parsed.get("user_id"))
            return status, parsed
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Not every response is JSON -- a photo comes back as JPEG bytes,
            # whose first byte (0xFF) is not valid UTF-8 and raises
            # UnicodeDecodeError rather than JSONDecodeError. Callers checking
            # a binary endpoint only need the status and the size.
            return status, {"_raw_bytes": len(raw),
                            "_raw": raw[:200].decode(errors="replace")}


class WsgiClient:
    """Same .request() shape as ApiClient, but dispatches through Flask's
    test client -- an in-process WSGI call, not a real socket. Used when
    verification is triggered from inside the app itself (StreakFit
    Control's "Run Verification"), so a single-worker deployment can't
    deadlock a request waiting to answer its own self-referential call.
    See scripts/verify_all.py's module docstring for the full rationale."""

    def __init__(self, flask_app):
        self._test_client = flask_app.test_client()
        self.base_url = "wsgi://in-process"
        self._qa_token = flask_app.config.get("QA_IN_PROCESS_TOKEN") or ""

    def request(self, method, path, token=None, body=None, raw_body=None,
                content_type=None, text=False, chunked=False):
        headers = {}
        if token:
            headers["Authorization"] = "Bearer " + token
        headers.update(_operator_header(path, os.environ.get("ADMIN_SECRET")))
        if chunked:
            # What gunicorn hands the app for a chunked request: no
            # Content-Length, and a server-terminated stream.
            import io as _io
            response = self._test_client.open(
                path, method=method, input_stream=_io.BytesIO(raw_body or b""),
                content_type=content_type or "application/json",
                headers={**headers, "Transfer-Encoding": "chunked"},
                environ_overrides={"wsgi.input_terminated": True})
            return response.status_code, (response.get_json(silent=True) or {})
        if text:
            response = self._test_client.open(path, method=method, json=body,
                                              headers=headers)
            return response.status_code, response.get_data(as_text=True)
        if raw_body is not None:
            response = self._test_client.open(
                path, method=method, data=raw_body, headers=headers,
                content_type=content_type or "application/octet-stream")
            data = response.get_json(silent=True)
            return response.status_code, (data if data is not None else {})
        qa_register = _is_qa_register(method, path, body)
        if qa_register:
            # The server process's own token: only code inside it can read it.
            headers[QA_PROVISIONING_HEADER] = self._qa_token
        response = self._test_client.open(path, method=method, json=body, headers=headers)
        data = response.get_json(silent=True)
        if qa_register and response.status_code == 201 and isinstance(data, dict):
            record_qa_account(self.base_url, body["username"], data.get("user_id"))
        return response.status_code, (data if data is not None else {})


class Results:
    """Records each check as it runs, prints it immediately, and renders
    the final pass/fail table. A `fatal` stops the run early only for
    setup failures nothing downstream could survive (e.g. can't register)."""

    def __init__(self):
        self.rows = []  # (name, passed, detail)

    def check(self, name, condition, detail=""):
        passed = bool(condition)
        self.rows.append((name, passed, detail))
        mark = "PASS" if passed else "FAIL"
        suffix = f"  — {detail}" if (detail and not passed) else ""
        print(f"  {mark:4s}  {name}{suffix}")
        return passed

    def fatal(self, message):
        print(f"\nFATAL: {message}")
        self.print_table()
        sys.exit(2)

    def all_passed(self):
        return all(ok for _, ok, _ in self.rows)

    def to_dict(self):
        """Plain-JSON-serializable summary -- used by StreakFit Control to
        hand results straight to the frontend and to VerificationRun.results_json,
        no stdout-parsing required."""
        total = len(self.rows)
        passed = sum(1 for _, ok, _ in self.rows if ok)
        return {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "checks": [{"name": name, "passed": ok, "detail": detail} for name, ok, detail in self.rows],
        }

    def print_table(self, title=None):
        total = len(self.rows)
        passed = sum(1 for _, ok, _ in self.rows if ok)
        failed = total - passed
        print("\n" + "-" * 60)
        if title:
            print(title)
        print(f"{passed} passed, {failed} failed, {total} total")
        print("-" * 60)
        if failed:
            print("\nFailed checks:")
            for name, ok, detail in self.rows:
                if not ok:
                    print(f"  - {name}: {detail}")


def resolve_base_url(positional, flag, env_value):
    """One consistent precedence order for every module's CLI entry point:
    positional arg > --base-url flag > $SMOKE_BASE_URL. With none of them the
    run stops (exit 2) before any request: there is no default target."""
    target = (positional or flag or env_value or "").strip()
    if not target:
        print(NO_TARGET_MESSAGE, file=sys.stderr)
        raise SystemExit(2)
    return target


def run_module_standalone(description, build_scenario, run_checks):
    """Shared `if __name__ == "__main__"` body every subsystem module uses,
    so the argparse/exit-code boilerplate exists in exactly one place.

    build_scenario(api, results) -> scenario   -- this module's own minimal
        setup when run on its own (e.g. chat.py registers users + creates
        a team; auth.py just registers users).
    run_checks(api, results, scenario) -> scenario -- the module's `run()`.
    """
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("base_url_positional", nargs="?", default=None, metavar="BASE_URL")
    parser.add_argument("--base-url", default=None)
    args = parser.parse_args()

    api = ApiClient(
        resolve_base_url(args.base_url_positional, args.base_url, os.environ.get("SMOKE_BASE_URL"))
    )
    results = Results()
    print(f"{description}\nTarget: {api.base_url}\n")

    scenario = build_scenario(api, results)
    run_checks(api, results, scenario)

    results.print_table()
    sys.exit(0 if results.all_passed() else 1)
