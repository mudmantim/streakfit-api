#!/usr/bin/env python3
"""Production build gate for StreakFit.

StreakFit has no bundler — `static/` is served as-is, so there is no compile
step that would fail on a broken reference. That is exactly why this exists:
without it, a renamed icon or a typo'd asset path ships silently and shows up
as a broken image in a user's browser. This script is the substitute for the
build a bundled app would get.

What it checks (all offline, no network, no database):

  1. Every local asset referenced by index.html, app.js, style.css, sw.js and
     manifest.json exists on disk. This is the broken-image gate.
  2. sw.js precache list is internally consistent — every entry exists, and the
     cache name carries a version so a deploy actually invalidates old caches.
  3. static/*.js parses (node --check), so a syntax error cannot reach users.
     Skipped with a warning if node is unavailable.
  4. manifest.json and every shipped JSON data file parse.
  5. app.py imports cleanly under production-shaped env vars.
  6. Every exercise in EXERCISE_LIBRARY has the illustration the API promises.
     The mission API hands the client `/static/exercises/{key}.svg`, so these
     references live in Python and are invisible to the static-file scan above —
     a renamed or missing SVG would reach a user as a broken image in the
     exercise modal.

Run:  make build-check     (or: python scripts/build_check.py)
Exit 0 = shippable, 1 = do not deploy.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

failures: list[str] = []
warnings: list[str] = []
checks_run = 0


def fail(msg: str) -> None:
    failures.append(msg)


def warn(msg: str) -> None:
    warnings.append(msg)


def resolve(ref: str) -> Path | None:
    """Map a URL reference to a repo path, or None if it isn't a local asset."""
    ref = ref.strip().strip("'\"")
    if not ref or ref.startswith(("http://", "https://", "//", "data:", "#", "mailto:")):
        return None
    ref = ref.split("?", 1)[0].split("#", 1)[0]
    if ref.startswith("/static/"):
        return STATIC / ref[len("/static/"):]
    return None


# ── 1 + 2. Asset references resolve to real files ────────────────────────────
def check_asset_references() -> None:
    global checks_run
    # (label, file, regex capturing candidate refs)
    sources = [
        ("index.html", STATIC / "index.html", r"""(?:src|href)\s*=\s*["']([^"']+)["']"""),
        ("app.js", STATIC / "app.js", r"""["'](/static/[^"']+)["']"""),
        ("style.css", STATIC / "style.css", r"""url\(\s*['"]?([^'")]+)"""),
        ("sw.js", STATIC / "sw.js", r"""["'](/static/[^"']+)["']"""),
    ]
    for label, path, pattern in sources:
        if not path.exists():
            fail(f"{label}: expected file {path} is missing")
            continue
        text = path.read_text(encoding="utf-8")
        for ref in sorted(set(re.findall(pattern, text))):
            target = resolve(ref)
            if target is None:
                continue
            checks_run += 1
            if not target.exists():
                fail(f"{label}: references {ref} — no such file ({target.relative_to(ROOT)})")

    manifest = STATIC / "manifest.json"
    if manifest.exists():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(f"manifest.json: invalid JSON — {exc}")
        else:
            for icon in data.get("icons", []):
                target = resolve(icon.get("src", ""))
                if target is None:
                    continue
                checks_run += 1
                if not target.exists():
                    fail(f"manifest.json: icon {icon['src']} — no such file")
            for key in ("start_url", "scope"):
                if not data.get(key):
                    fail(f"manifest.json: missing required key {key!r} (PWA install breaks)")


def check_service_worker() -> None:
    global checks_run
    sw = STATIC / "sw.js"
    if not sw.exists():
        fail("sw.js is missing — offline shell and cache busting are gone")
        return
    text = sw.read_text(encoding="utf-8")

    checks_run += 1
    cache_name = re.search(r"""const\s+CACHE\s*=\s*['"]([^'"]+)['"]""", text)
    if not cache_name:
        fail("sw.js: no `const CACHE = '...'` — cannot verify cache versioning")
    elif not re.search(r"v\d+", cache_name.group(1)):
        fail(
            f"sw.js: cache name {cache_name.group(1)!r} has no version token (expected e.g. "
            "'streakfit-v0747'); without one a deploy cannot invalidate stale caches"
        )

    checks_run += 1
    static_list = re.search(r"const\s+STATIC\s*=\s*\[(.*?)\]", text, re.S)
    if not static_list:
        fail("sw.js: no STATIC precache array found")
    else:
        entries = re.findall(r"""['"]([^'"]+)['"]""", static_list.group(1))
        if not entries:
            fail("sw.js: STATIC precache array is empty")
        # addAll() rejects atomically: ONE missing entry silently kills install
        # for the whole app, so every entry matters.
        for entry in entries:
            target = resolve(entry)
            if target is not None and not target.exists():
                fail(f"sw.js: precache entry {entry} does not exist — caches.addAll() would reject")


# ── 3. JavaScript parses ─────────────────────────────────────────────────────
def check_js_syntax() -> None:
    global checks_run
    node = shutil.which("node")
    js_files = sorted(STATIC.glob("*.js"))
    if not js_files:
        fail("static/ contains no .js files")
        return
    if not node:
        warn(f"node not found — skipped syntax check of {len(js_files)} JS file(s)")
        return
    for js in js_files:
        checks_run += 1
        proc = subprocess.run(
            [node, "--check", str(js)], capture_output=True, text=True, timeout=60, check=False
        )
        if proc.returncode != 0:
            fail(f"{js.name}: JavaScript syntax error — {proc.stderr.strip().splitlines()[:3]}")


# ── 3b. The API client survives a response that is not JSON ─────────────────
_API_GUARD_PROBE = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
const start = src.indexOf('async function api(path, method, body) {');
if (start < 0) { console.error('api() not found'); process.exit(2); }
const end = src.indexOf('\n}', src.indexOf('return { status: res.status, data: data };', start)) + 2;
let resp;
// _dropStaleAccountView (R-2, 2026-12) only acts on a gated device with an account view open; false here.
// _accountEpoch (2026-12-22) only drops replies when the account changed meanwhile; it does not here.
const api = new Function('localStorage','fetch','showView','setError','_dropStaleAccountView','_accountEpoch',
  src.slice(start, end) + '; return api;')(
  { getItem: () => null, removeItem: () => {} }, async () => resp, () => {}, () => {}, () => false, 0);
let bad = 0;
const cases = [
  [502, () => { throw new SyntaxError('Unexpected token <'); }],
  [403, () => { throw new SyntaxError('Unexpected token <'); }],
  [204, () => { throw new SyntaxError('Unexpected end of JSON input'); }],
  [200, () => ({ ok: true })],
];
(async () => {
  for (const [status, body] of cases) {
    resp = { status, json: async () => body() };
    try {
      const out = await api('/api/probe');
      if (!out || !out.data || typeof out.data !== 'object') {
        console.error('status ' + status + ' returned no usable object'); bad++;
      }
    } catch (e) { console.error('status ' + status + ' rejected: ' + e.message); bad++; }
  }
  process.exit(bad ? 1 : 0);
})();
"""


def check_api_client_guard() -> None:
    """A response that is not JSON must not reject an uncaught promise.

    `api()` wraps its try/catch around the fetch, not the parse, so an
    unguarded `await res.json()` turns any HTML error body — a platform 502, a
    gateway timeout, a proxy page — into an unhandled rejection. The caller
    never resolves and the user gets a control that silently does nothing:
    exactly the shape of the Side Quest regression.

    Here rather than in the browser harness because it needs no server, and
    because the bodies that trigger it come from infrastructure a local run
    never produces.
    """
    global checks_run
    node = shutil.which("node")
    app_js = STATIC / "app.js"
    if not node:
        warn("node not found — skipped the api() non-JSON guard check")
        return
    if not app_js.exists():
        fail("static/app.js is missing")
        return
    checks_run += 1
    proc = subprocess.run([node, "-e", _API_GUARD_PROBE, str(app_js)],
                          capture_output=True, text=True, timeout=60, check=False)
    if proc.returncode == 2:
        warn("api() could not be located in app.js — guard check skipped "
             f"({proc.stderr.strip()})")
    elif proc.returncode != 0:
        fail("app.js: api() rejects on a non-JSON response — "
             f"{proc.stderr.strip().splitlines()[:3]}")


# ── 4. Shipped JSON parses ───────────────────────────────────────────────────
def check_json_files() -> None:
    global checks_run
    for path in sorted(ROOT.glob("*.json")) + sorted(STATIC.glob("*.json")):
        checks_run += 1
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(f"{path.relative_to(ROOT)}: invalid JSON — {exc}")


# ── 5. The app imports under production-shaped env ───────────────────────────
def check_app_imports() -> None:
    global checks_run
    checks_run += 1
    env = dict(os.environ)
    env.update(
        SECRET_KEY="build-check-not-for-production",
        JWT_SECRET_KEY="build-check-not-for-production",
        # A file-backed SQLite URL keeps import side effects off any real DB.
        DATABASE_URL="sqlite:///build_check_import_only.db",
    )
    # Must NOT be set: it would make the import assert Alembic head and exit.
    env.pop("STREAKFIT_ENFORCE_DB_HEAD", None)
    proc = subprocess.run(
        [sys.executable, "-c", "import app; assert app.app"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=180, check=False,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-5:]
        fail("app.py does not import cleanly:\n    " + "\n    ".join(tail))
    (ROOT / "build_check_import_only.db").unlink(missing_ok=True)
    (ROOT / "instance" / "build_check_import_only.db").unlink(missing_ok=True)


# ── 5b. The migration chain is one straight line ──────────────────────────────
def check_migration_chain() -> None:
    """Exactly one head, every revision reachable from it, no merge or branch
    point. Two heads make `flask db upgrade` and the boot head check fail -- at
    deploy time, on the server. Caught here, it fails in CI instead. (A
    staging-only failure migration on a release branch is the realistic way to
    get here; see the staging/predeploy-fails rehearsal.)"""
    global checks_run
    checks_run += 1
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    if len(heads) != 1:
        fail(f"migration chain has {len(heads)} heads ({', '.join(sorted(heads))}); expected exactly 1")
        return
    revisions = list(script.walk_revisions())
    branched = [r.revision for r in revisions if len(r.nextrev) > 1]
    merges = [r.revision for r in revisions if isinstance(r.down_revision, (tuple, list))]
    if branched or merges:
        fail(f"migration chain is not linear: branch points {branched}, merge points {merges}")
    files = list((ROOT / "migrations" / "versions").glob("*.py"))
    if len(files) != len(revisions):
        fail(f"{len(files)} migration files but {len(revisions)} revisions reachable from head {heads[0]}")


# ── 6. Server-generated exercise illustrations exist ─────────────────────────
def check_exercise_illustrations() -> None:
    """The API promises /static/exercises/{key}.svg for every exercise it serves.

    Run in a subprocess so importing app.py cannot leave state behind in this
    process, and so a missing dependency shows up as one clear failure.
    """
    global checks_run
    checks_run += 1
    probe = (
        "import json, os, sys;"
        "import app;"
        "keys=sorted({e['key'] for pools in app.EXERCISE_LIBRARY.values()"
        " for exs in pools.values() for e in exs});"
        "print(json.dumps(keys))"
    )
    env = dict(os.environ)
    env.update(
        SECRET_KEY="build-check-not-for-production",
        JWT_SECRET_KEY="build-check-not-for-production",
        DATABASE_URL="sqlite:///build_check_exercises_only.db",
    )
    env.pop("STREAKFIT_ENFORCE_DB_HEAD", None)
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=180, check=False,
    )
    (ROOT / "build_check_exercises_only.db").unlink(missing_ok=True)
    (ROOT / "instance" / "build_check_exercises_only.db").unlink(missing_ok=True)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-4:]
        fail("could not read EXERCISE_LIBRARY:\n    " + "\n    ".join(tail))
        return
    try:
        keys = json.loads(proc.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        fail(f"could not parse exercise keys from probe output — {exc}")
        return
    if not keys:
        fail("EXERCISE_LIBRARY yielded zero exercise keys — the check would pass vacuously")
        return
    missing = [k for k in keys if not (STATIC / "exercises" / f"{k}.svg").exists()]
    if missing:
        shown = ", ".join(missing[:10]) + (f" (+{len(missing) - 10} more)" if len(missing) > 10 else "")
        fail(
            f"{len(missing)} of {len(keys)} exercises have no illustration at "
            f"static/exercises/<key>.svg — the exercise modal would show a broken image: {shown}"
        )


# Routes that legitimately have no caller in static/app.js, with the reason.
# Anything NOT listed here must be reachable from the app, or it is a feature
# users cannot get to.
UNCALLED_ROUTE_ALLOWLIST = {
    "/api/admin/stats": "admin console (static/admin.html)",
    "/api/admin/project-status": "admin console",
    "/api/admin/system-health": "admin console",
    "/api/admin/verify": "admin console",
    "/api/admin/verify/status": "admin console",
    "/api/admin/verify/history": "admin console",
    # Operator-only by design, same as the rest of /api/admin/*. The people
    # these serve are not in the app; a frontend caller would be decorative.
    # Reachability is covered by tests/test_moderation.py, which drives the
    # queue, the detail view and every action over HTTP.
    "/api/admin/reports": "admin console — moderation queue",
    "/api/admin/reports/<string:public_id>": "admin console — report detail and evidence",
    "/api/admin/reports/<string:public_id>/action": "admin console — moderation actions",
    "/api/admin/reports/<string:public_id>/photo-evidence": "admin console — encrypted evidence, operator only by design",
    "/api/admin/reports/<string:public_id>/legal-hold": "admin console — legal hold",
    "/api/admin/appeals": "admin console — appeal queue",
    "/api/admin/appeals/<string:public_id>/decide": "admin console — appeal disposition",
    "/api/challenges/<int:challenge_id>": "single-challenge detail; list view carries the same data",
    "/api/teams/<int:team_id>/campfire": "campfire summary is embedded in GET /api/teams/<id>",
    # Machine-facing by design. Mudman Command's verifier probes a running app
    # over HTTP and has no session and no browser; a frontend caller would not
    # make these more reachable, it would make them decorative. Covered by
    # tests/test_qualification_endpoints.py and by an actual run of Command's
    # verifier — see docs/qualification/mudman-command.md.
    "/api/health": "liveness probe for Mudman Command and the platform, not the UI",
    "/api/build-identity": "build identity for Mudman Command's verifier",
    "/api/verification/self": "subsystem self-checks for Mudman Command's verifier",
}


def check_api_routes_are_reachable() -> None:
    """Every API route must be reachable from the frontend, or explicitly excused.

    This exists because of the R2 team layer: several endpoints shipped working,
    tested, and completely unreachable through the UI, and only a much later
    stability review noticed. A route with no caller is not a finished feature,
    so the build gate now says so out loud instead of leaving it to be found by
    someone reading the code a year later.
    """
    global checks_run
    checks_run += 1

    app_py = (ROOT / "app.py").read_text(encoding="utf-8")
    routes = re.findall(r"@app\.route\(\s*['\"]([^'\"]+)['\"]", app_py)
    api_routes = sorted({r for r in routes if r.startswith("/api/")})
    if not api_routes:
        fail("found no /api/ routes in app.py — this check would pass vacuously")
        return

    raw = "\n".join(
        (STATIC / name).read_text(encoding="utf-8")
        for name in ("app.js", "admin.html")
        if (STATIC / name).exists()
    )
    # Comments must not count as callers. A comment that merely *mentions* a
    # route (including one explaining that the route had no caller) would
    # otherwise satisfy this check and hide the very problem it exists to find.
    caller_lines = []
    in_block = False
    for line in raw.splitlines():
        stripped = line.strip()
        if in_block:
            if "*/" in stripped:
                in_block = False
                stripped = stripped.split("*/", 1)[1]
            else:
                continue
        if stripped.startswith("/*"):
            in_block = "*/" not in stripped
            if not in_block:
                stripped = stripped.split("*/", 1)[1]
            else:
                continue
        if stripped.startswith("//") or stripped.startswith("*"):
            continue
        caller_lines.append(stripped)
    callers = "\n".join(caller_lines)

    unreachable = []
    for route in api_routes:
        # '/api/teams/<int:team_id>/messages' -> require "/api/teams/" and then
        # "/messages" on the same line. The gap has to tolerate the way app.js
        # builds these: string concatenation, quotes and template literals, e.g.
        #   api('/api/teams/' + teamId + '/messages')
        literal = re.sub(r"<[^>]+>", "\x00", route)
        parts = [re.escape(p) for p in literal.split("\x00") if p]
        pattern = "[^\\n]{0,80}?".join(parts)
        if not re.search(pattern, callers):
            if route not in UNCALLED_ROUTE_ALLOWLIST:
                unreachable.append(route)

    if unreachable:
        fail(
            f"{len(unreachable)} API route(s) have no caller in the frontend — "
            f"built but unreachable through the UI: {', '.join(unreachable)}. "
            "Wire them up, or add them to UNCALLED_ROUTE_ALLOWLIST with a reason."
        )

    stale = [r for r in UNCALLED_ROUTE_ALLOWLIST if r not in api_routes]
    if stale:
        warn(f"allowlisted routes no longer exist in app.py: {', '.join(stale)}")


def check_shell_version_coherence() -> None:
    """D49: the served `/` document must reference its executable/style assets by
    content-versioned URLs, and the service worker must key its cache on the full
    URL (no ignoreSearch). Together these stop new HTML from pairing with a
    previous release's cached JS/CSS."""
    global checks_run
    sw = (STATIC / "sw.js").read_text(encoding="utf-8")

    checks_run += 1
    if "ignoreSearch" in sw:
        fail("sw.js uses ignoreSearch — the ?v= content version would be ignored and "
             "D49 (stale-asset) returns")

    # Render the document the way the `/` route does and assert versioning.
    env = dict(os.environ, DATABASE_URL="sqlite:///:memory:", SECRET_KEY="x",
               JWT_SECRET_KEY="x", ADMIN_SECRET="x")
    # Render through the REAL `/` route (the Flask test client), not the helper,
    # so this gate fails if the route is ever disconnected from the versioning.
    probe = subprocess.run(
        [sys.executable, "-c",
         "import app; r=app.app.test_client().get('/'); "
         "import sys; sys.stdout.write(r.get_data(as_text=True))"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
    checks_run += 1
    if probe.returncode != 0:
        fail("could not render `/` via the Flask test client:\n    "
             + "\n    ".join((probe.stderr or "").strip().splitlines()[-4:]))
        return
    html = probe.stdout
    for name in ("app.js", "rickie-roam.js", "style.css"):
        checks_run += 1
        if re.search(r'(?:src|href)="/static/' + re.escape(name) + r'"', html):
            fail(f"served document references /static/{name} WITHOUT a ?v= content "
                 "version — new HTML could run with the old cached asset (D49)")
        elif not re.search(r'/static/' + re.escape(name) + r'\?v=[0-9a-f]{16,}', html):
            fail(f"served document does not content-version /static/{name}")


def main() -> int:
    for check in (
        check_asset_references,
        check_service_worker,
        check_shell_version_coherence,
        check_js_syntax,
        check_api_client_guard,
        check_json_files,
        check_app_imports,
        check_migration_chain,
        check_exercise_illustrations,
        check_api_routes_are_reachable,
    ):
        try:
            check()
        except Exception as exc:  # a crashing check must not read as a pass
            fail(f"{check.__name__} crashed: {type(exc).__name__}: {exc}")

    for w in warnings:
        print(f"WARN  {w}")
    if failures:
        print(f"\nBUILD CHECK FAILED — {len(failures)} problem(s):\n")
        for f in failures:
            print(f"  ✗ {f}")
        return 1
    print(f"BUILD CHECK PASSED — {checks_run} assertions, 0 problems.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
