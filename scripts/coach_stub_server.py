#!/usr/bin/env python3
"""StreakFit on this machine with a stand-in for the AI provider.

For checking what Ask Rickie does behind the paid safety check without a key,
a network call or a cost: scripts/verification/coach.py runs its extra checks
against it, and a person can open it in a browser. Never a deployed target: it
listens on 127.0.0.1 only, always uses its own throwaway SQLite file, and
replaces the Anthropic client before the first request.

    export STREAKFIT_QA_PROVISIONING_SECRET=stub ADMIN_SECRET=<any long text>
    export STREAKFIT_VERIFY_ADMIN_SECRET=$ADMIN_SECRET STREAKFIT_QA_LEDGER=/tmp/stub-ledger.jsonl
    python scripts/coach_stub_server.py --port 5077
    python scripts/verification/coach.py http://127.0.0.1:5077      # in another shell, same exports

The stand-in answers the safety check RISK for a message holding "point of
me", fails for one holding "[stub: check down]", and says OK to the rest.
GET /__coach_stub says it is the stub and counts the calls of each kind.
"""
import argparse
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=5077)
    port = parser.parse_args().port

    with tempfile.TemporaryDirectory(prefix="streakfit-coach-stub-") as folder:
        # Set, not defaulted: whatever is in the shell, this never opens
        # another database or uses a real key.
        os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(folder, "stub.db")
        os.environ["ANTHROPIC_API_KEY"] = ""
        os.environ["SECRET_KEY"] = "coach-stub-not-for-production"
        os.environ["JWT_SECRET_KEY"] = "coach-stub-jwt-not-for-production"
        os.environ["STREAKFIT_QA_LEDGER"] = os.path.join(folder, "qa-ledger.jsonl")
        os.environ["STREAKFIT_AGE_POLICY"] = "enforce"          # as in production
        os.environ.pop("STREAKFIT_COACH_SAFETY_CHECK", None)
        sys.path.insert(0, ROOT)
        import app as appmod

        calls = {"screen": 0, "main": 0}

        class _Messages:
            def create(self, **kwargs):
                text = "Stand-in Rickie: nice work, keep going."
                if kwargs.get("system") == appmod._COACH_SAFETY_SCREEN_PROMPT:
                    calls["screen"] += 1
                    message = kwargs["messages"][0]["content"]
                    if "[stub: check down]" in message:
                        raise RuntimeError("stub: the safety check is down")
                    text = "RISK" if "point of me" in message else "OK"
                else:
                    calls["main"] += 1
                return types.SimpleNamespace(
                    content=[types.SimpleNamespace(type="text", text=text)], stop_reason="end_turn")

        class _Client:
            def __init__(self, *args, **kwargs):
                self.messages = _Messages()

        appmod._anthropic_lib.Anthropic = _Client
        appmod._anthropic_api_key = "stub-not-a-key"

        @appmod.app.route("/__coach_stub")
        def _coach_stub():
            return {"coach_stub": True, **calls}

        with appmod.app.app_context():
            appmod.db.create_all()
        appmod.app.run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()
