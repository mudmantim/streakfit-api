"""Kids mode (Route B, mixed audience) and the L-1/C-1 review follow-ups.

STREAKFIT_CHILD_SAFETY_DECISIONS.md section 13 (Tim, 2026-11-17): under-13s
are not blocked (FTC COPPA FAQ D.4/D.6). An under-13 answer is offered an
on-device Kids mode that collects, uses and discloses no personal
information: no account, progress in localStorage only, no identifier and
no network call of any kind from the page, no analytics, no chat, photos,
free text, AI, teams or notifications.

Also here, from REVIEW_STREAKFIT_L1_C1_2026-11-17.md:
  K-1  the locked notice's Kids mode exists and is linked;
  S-1  an adult whose only other teammate is hidden can leave and delete;
  S-2  a locked child who owns a team with members can delete themselves;
  S-3  the /admin first tap ({}) and every non-literal body is a dry run;
  N-1  operator deletion refuses while STREAKFIT_AGE_POLICY=off;
  N-6  the migration backfill writes UTC;
  N-7  age_locked_at is in the person's own export.

Every test here except the S-3 guards FAILS on 9ec1794 (no /kids, the
under-13 sign-up is a 403 dead end, and the S-1/S-2/N-1/N-7 behaviour is the
old one). The S-3 cases pass there by construction: they pin behaviour that
was right but unguarded (mutant M4). All accounts are synthetic.
"""
import json
import logging
import re
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest
from flask_jwt_extended import create_access_token
from werkzeug.security import generate_password_hash

import app as appmod
import streakfit_content
from app import ModerationAction, Team, TeamMembership, User, db
from conftest import auth_headers

ROOT = Path(__file__).resolve().parent.parent
ADMIN_SECRET = "kids-test-admin-secret-not-for-production"
SECRET = {"X-Admin-Secret": ADMIN_SECRET}


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    monkeypatch.setenv("ADMIN_SECRET", ADMIN_SECRET)
    for var in ("STREAKFIT_TEEN_CAPABILITIES", "STREAKFIT_CHILD_LOCK_RETENTION_DAYS",
                "STREAKFIT_CHILD_LOCK_SWEEP"):
        monkeypatch.delenv(var, raising=False)
    appmod._ASSET_VERSION_CACHE.pop('__rendered_kids__', None)
    yield
    appmod._ASSET_VERSION_CACHE.pop('__rendered_kids__', None)


def _user(name, band=appmod.AGE_ADULT, locked_days_ago=None, password="x"):
    u = User(username=name, password_hash=generate_password_hash(password, method="pbkdf2:sha256"),
             age_band=band)
    if locked_days_ago is not None:
        u.age_locked_at = datetime.utcnow() - timedelta(days=locked_days_ago)
    db.session.add(u)
    db.session.commit()
    return u


def _tok(u):
    return auth_headers(create_access_token(identity=str(u.id)))


def _team(owner, *members, name="Synthetic Kids Team"):
    team = Team(name=name, created_by_user_id=owner.id)
    db.session.add(team)
    db.session.commit()
    db.session.add(appmod.TeamInviteCode(team_id=team.id, code=f"KMT{team.id:03d}"))
    db.session.add(appmod.TeamCampfire(team_id=team.id, total_team_missions=0))
    for i, u in enumerate((owner,) + members):
        db.session.add(TeamMembership(team_id=team.id, user_id=u.id,
                                      joined_at=datetime.utcnow() - timedelta(days=10 - i)))
    db.session.commit()
    return team


def _lock(u, days_ago=0):
    u.age_band = appmod.AGE_CHILD
    u.age_locked_at = datetime.utcnow() - timedelta(days=days_ago)
    db.session.commit()


def _exists(model, pk):
    db.session.expire_all()
    return db.session.get(model, pk) is not None


def _young_year():
    return appmod.datetime.utcnow().year - 9


class _Refs(HTMLParser):
    """Every URL a page makes the browser load or offers as a link."""

    def __init__(self):
        super().__init__()
        self.loads, self.links, self.tags = [], [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a))
        if tag in ("script", "img", "iframe", "audio", "video", "source", "embed") and a.get("src"):
            self.loads.append(a["src"])
        if tag == "link" and a.get("href"):
            self.loads.append(a["href"])
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])


def _kids_page(client, **kw):
    r = client.get("/kids", **kw)
    assert r.status_code == 200, r.status_code
    return r


def _embedded_content(html):
    m = re.search(r'<script id="kids-content" type="application/json">(.*?)</script>', html, re.S)
    assert m, "the page carries no embedded content"
    return json.loads(m.group(1))


def _code_only(js):
    """kids.js without its comments, so a comment that NAMES fetch is not
    mistaken for a call to it."""
    js = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    return "\n".join(line.split("//")[0] if not line.strip().startswith("//") else ""
                     for line in js.splitlines())


# ── The age screen: an offer, never a dead end ─────────────────────────────

def test_under_13_signup_is_offered_kids_mode_and_creates_nothing(client, app, caplog):
    year = _young_year()
    before = User.query.count()
    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/register", json={"username": "synth_kid_offer",
                                               "password": "Synthetic123!",
                                               "birth_month": 6, "birth_year": year})
    body = r.get_json()
    assert r.status_code == 200, body
    assert body["kids_mode"] is True and body["account_created"] is False
    assert body["kids_mode_url"] == "/kids"
    assert "Kids mode" in body["message"] and "no account" in body["message"]
    assert "Sorry" not in body["message"] and "can't" not in body["message"]
    assert "access_token" not in body and "error" not in body
    assert User.query.count() == before
    assert str(year) not in caplog.text and "synth_kid_offer" not in caplog.text
    # ...and the offer leads somewhere real.
    assert client.get(body["kids_mode_url"]).status_code == 200


def test_the_age_question_stays_neutral(client):
    html = client.get("/").get_data(as_text=True)
    form = html[html.index('<form id="register-form"'):html.index("</form>", html.index('<form id="register-form"'))]
    assert "selected" not in form            # no default
    assert not re.search(r"\b1[38]\b", re.sub(r"<!--.*?-->", "", form, flags=re.S))
    assert "Kids mode" not in form           # nothing steers an answer
    # The offer sits outside the form and is hidden until an under-13 answer.
    assert re.search(r'<div id="kids-offer"[^>]*\bhidden\b', html)
    assert 'id="register-unavailable"' not in html


def test_the_page_offers_kids_mode_where_the_dead_end_was():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "_applySignupAgeGate" not in js and "signupUnavailable" not in js
    assert "'not_eligible'" not in js
    # The sign-up handler, init and the Register tab all lead to the offer.
    handler = js[js.index("async function handleRegister"):js.index("function _resetAccountState")]
    assert "_enterKidsModeOffer" in handler and "_isUnder13(birth)" in handler
    init = js[js.index("async function init()"):]
    assert "_showKidsModeOffer()" in init[:400]
    tab = js[js.index("function showTab("):js.index("function setError(")]
    assert "_ageGated()" in tab and "_showKidsModeOffer()" in tab
    # A device that answered under 13 sends not even anonymous event counts
    # while signed out, and its no-account mode is Kids mode.
    fire = js[js.index("function fireEvent("):js.index("async function api(")]
    assert "_ageGated()" in fire.split("fetch(")[0]
    guest = js[js.index("function handleGuestMode()"):]
    assert "openKidsMode()" in guest[:400]


# ── K-1: the locked notice's Kids mode is real and linked ──────────────────

def test_the_locked_notice_links_to_a_kids_mode_that_exists(client, app):
    kid = _user("km_locked_notice", band=appmod.AGE_CHILD, locked_days_ago=1)
    me = client.get("/api/me", headers=_tok(kid)).get_json()
    assert me["account_locked"] is True and "Kids mode" in me["account_locked_message"]
    assert me["kids_mode_url"] == "/kids"
    lock = client.get("/api/daily", headers=_tok(kid))
    assert lock.status_code == 403 and lock.get_json()["kids_mode_url"] == "/kids"
    assert client.get("/kids").status_code == 200
    adult = _user("km_adult_notice")
    assert client.get("/api/me", headers=_tok(adult)).get_json()["kids_mode_url"] is None
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    sheet = js[js.index("function openLockedAccount("):js.index("// ── Init")]
    assert "AGE_COPY.useKids" in sheet and "openKidsMode()" in sheet
    assert "localStorage.removeItem('streakfit_token')" in sheet


# ── Kids mode collects nothing ─────────────────────────────────────────────

def test_kids_mode_sets_no_cookie_and_forbids_every_network_call(client):
    r = _kids_page(client)
    assert "Set-Cookie" not in r.headers
    csp = r.headers["Content-Security-Policy"]
    assert "connect-src 'none'" in csp and "form-action 'none'" in csp
    assert "default-src 'self'" in csp and "script-src 'self'" in csp
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["Cache-Control"] == "no-cache"


def test_kids_mode_loads_only_its_own_static_files_and_none_sets_a_cookie(client):
    html = _kids_page(client).get_data(as_text=True)
    refs = _Refs()
    refs.feed(html)
    assert refs.loads, "nothing found to load"
    for url in refs.loads:
        assert url.startswith("/static/"), url           # same origin, no CDN, no font host
        assert "//" not in url and "?" not in url.replace("?v=", "", 1), url
        asset = client.get(url)
        assert asset.status_code == 200, url
        assert "Set-Cookie" not in asset.headers, url
    assert refs.links == ["/"]                           # "Leave Kids mode"
    assert "http://" not in html and "https://" not in html


def test_the_kids_page_has_nothing_a_child_could_type_into(client):
    html = _kids_page(client).get_data(as_text=True)
    refs = _Refs()
    refs.feed(html)
    tags = {t for t, _a in refs.tags}
    assert not tags & {"form", "input", "textarea", "select", "iframe", "object", "embed"}
    assert "contenteditable" not in html.lower()
    code = _code_only((ROOT / "static" / "kids.js").read_text(encoding="utf-8"))
    for tag in ("input", "textarea", "form", "iframe", "select"):
        assert f"createElement('{tag}')" not in code and f'createElement("{tag}")' not in code


def test_kids_mode_script_makes_no_network_call_and_reads_no_account():
    code = _code_only((ROOT / "static" / "kids.js").read_text(encoding="utf-8"))
    # The one mention of the account token allowed: removing it when the
    # Kids mode epoch can't be saved (re-review R-6). Never read or sent.
    allowed = "localStorage.removeItem('streakfit_token')"
    assert code.count("streakfit_token") == code.count(allowed) <= 1
    code = code.replace(allowed, "")
    for forbidden in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource",
                      "import(", "/api/", "streakfit_token", "Notification", "PushManager",
                      "document.cookie", "indexedDB", "postMessage", "window.open",
                      "location.href =", "Image()", "navigator.userAgent"):
        assert forbidden not in code, forbidden
    # Its only storage is under its own prefix, plus the age-screen flag.
    keys = set(re.findall(r"localStorage\.(?:get|set|remove)Item\(([^,)]+)", code))
    assert keys <= {"STORE_KEY", "GATE_KEY", "EPOCH_KEY", "k"}, keys
    assert "var STORE_KEY = 'sf_kids_v1'" in code and "var KIDS_PREFIX = 'sf_kids_'" in code


def test_kids_mode_accepts_no_write_and_reads_nothing_from_the_request(client):
    plain = _kids_page(client).get_data()
    noisy = client.get("/kids?uid=123&ref=abc", headers={"Cookie": "sid=abc", "X-Device": "d1",
                                                         "Authorization": "Bearer nope"})
    assert noisy.status_code == 200 and noisy.get_data() == plain
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/kids", json={"x": 1}).status_code == 405


def test_the_service_worker_keeps_kids_mode_working_offline_and_adds_no_call():
    sw = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")
    block = sw[sw.index("url.pathname === '/kids'"):sw.index("// Cache-first for static assets")]
    assert "fetch(e.request)" in block and "caches.match(e.request)" in block
    assert "method" not in block and "body" not in block


# ── Kids mode content ──────────────────────────────────────────────────────

def test_kids_mode_shows_only_content_for_ages_12_and_under(client, monkeypatch):
    adult_only = {"id": "SF-TEST-ADULT", "type": "fact", "category": "TEST",
                  "text": "SYNTHETIC-ADULT-ONLY-LINE", "min_age": 16, "stage": "accepted"}
    teen_joke = {"id": "SF-TEST-TEEN", "type": "joke", "category": "TEST",
                 "text": "SYNTHETIC-TEEN-JOKE", "min_age": 13, "stage": "accepted"}
    kid_line = {"id": "SF-TEST-KID", "type": "riddle", "category": "TEST",
                "text": "SYNTHETIC-KID-RIDDLE", "min_age": 9, "stage": "accepted"}
    monkeypatch.setattr(streakfit_content, "SERVED",
                        list(streakfit_content.SERVED) + [adult_only, teen_joke, kid_line])
    html = _kids_page(client).get_data(as_text=True)
    content = _embedded_content(html)
    assert content["max_content_age"] == 12
    assert "SYNTHETIC-ADULT-ONLY-LINE" not in html and "SYNTHETIC-TEEN-JOKE" not in html
    assert "SYNTHETIC-KID-RIDDLE" in html
    by_text = {i["text"]: i for i in streakfit_content.SERVED if "text" in i}
    for item in content["discoveries"]:
        assert int(by_text[item["text"]].get("min_age", 99)) <= 12
    for joke in content["jokes"]:
        assert int(by_text[joke].get("min_age", 99)) <= 12
    assert content["discoveries"] and content["jokes"]


def test_kids_mode_exercises_are_the_family_friendly_beginner_set(client):
    content = _embedded_content(_kids_page(client).get_data(as_text=True))
    beginner = {ex["key"]: ex for exs in appmod.EXERCISE_LIBRARY["beginner"].values() for ex in exs}
    seen = [ex for exs in content["exercises"].values() for ex in exs]
    assert len(content["exercises"]) == 5 and seen
    for ex in seen:
        assert ex["key"] in beginner and beginner[ex["key"]]["family_friendly"] is True
        assert ex["image_url"] == f"/static/exercises/{ex['key']}.svg"
        assert set(ex) == {"key", "name", "category", "reps_or_duration", "instructions", "image_url"}


def test_the_embedded_content_cannot_close_its_script_element(client, monkeypatch):
    evil = {"id": "SF-TEST-EVIL", "type": "fact", "category": "TEST", "min_age": 9,
            "stage": "accepted", "text": "</script><script>alert(1)</script>"}
    monkeypatch.setattr(streakfit_content, "SERVED", list(streakfit_content.SERVED) + [evil])
    html = _kids_page(client).get_data(as_text=True)
    assert "</script><script>alert(1)" not in html
    assert any(d["text"] == evil["text"] for d in _embedded_content(html)["discoveries"])


def test_kids_mode_has_no_pressure_or_guilt_copy(client):
    page = _kids_page(client).get_data(as_text=True)
    page = re.sub(r'<script id="kids-content".*?</script>', "", page, flags=re.S)
    js = (ROOT / "static" / "kids.js").read_text(encoding="utf-8")
    lines = js[js.index("var LINES"):js.index("var POSES")]
    for text in (page, lines):
        low = text.lower()
        for phrase in ("don't break", "dont break", "lose your", "you missed", "missed a day",
                       "don't lose", "before it's too late", "hurry", "only today",
                       "your streak will", "come back tomorrow", "you'll lose"):
            assert phrase not in low, phrase


def test_the_about_note_says_what_happens_to_progress(client):
    page = _kids_page(client).get_data(as_text=True)
    assert "About Kids mode" in page
    assert "stays on this device" in page
    assert "don't need an account" in page
    assert "cleared" in page and "erased" in page
    assert 'id="kids-delete"' in page and "Delete Kids mode data" in page


def test_the_delete_button_removes_every_kids_mode_key():
    code = _code_only((ROOT / "static" / "kids.js").read_text(encoding="utf-8"))
    fn = code[code.index("function deleteAll()"):code.index("function streakInfo(")]
    assert "k.indexOf(KIDS_PREFIX) === 0" in fn and "localStorage.removeItem(k)" in fn
    handler = code[code.index("el('kids-delete-yes')"):]
    assert "deleteAll()" in handler[:200] and "state = emptyState()" in handler[:300]


# ── S-1: an adult whose only other teammate is hidden ──────────────────────

def _hidden_only_team(prefix):
    owner = _user(f"{prefix}_owner")
    kid = _user(f"{prefix}_kid")
    team = _team(owner, kid)
    _lock(kid)
    return owner, kid, team


def test_s1_the_owner_is_told_exactly_what_a_solo_owner_is_told(client, app):
    owner, _kid, team = _hidden_only_team("s1a")
    solo_owner = _user("s1a_solo")
    solo = _team(solo_owner, name="Synthetic Solo")
    hidden = client.post(f"/api/teams/{team.id}/leave", json={}, headers=_tok(owner))
    alone = client.post(f"/api/teams/{solo.id}/leave", json={}, headers=_tok(solo_owner))
    assert hidden.status_code == alone.status_code == 409
    assert hidden.get_json() == alone.get_json()
    assert hidden.get_json()["error"] == "team_will_be_deleted"


def test_s1_the_owner_can_leave_and_the_team_goes_as_their_roster_promised(client, app):
    owner, kid, team = _hidden_only_team("s1b")
    roster = client.get(f"/api/teams/{team.id}", headers=_tok(owner)).get_json()
    assert roster["member_count"] == 1            # what the client decides from
    r = client.post(f"/api/teams/{team.id}/leave", json={"delete_team": True}, headers=_tok(owner))
    assert r.status_code == 200, r.get_json()
    assert not _exists(Team, team.id)
    assert TeamMembership.query.filter_by(user_id=kid.id).count() == 0
    assert _exists(User, kid.id)                  # the child's account is the L-1 path's


def test_s1_the_owner_can_delete_their_account(client, app):
    owner, kid, team = _hidden_only_team("s1c")
    owner_id = owner.id
    r = client.delete("/api/me", json={"password": "x"}, headers=_tok(owner))
    assert r.status_code == 200, r.get_json()
    assert not _exists(User, owner_id) and not _exists(Team, team.id)
    assert _exists(User, kid.id)


def test_s1_a_hidden_member_is_never_a_choice_and_visible_members_still_are(client, app):
    owner = _user("s1d_owner")
    kid = _user("s1d_kid")
    mate = _user("s1d_mate")
    team = _team(owner, kid, mate)
    _lock(kid)
    r = client.post(f"/api/teams/{team.id}/leave", json={}, headers=_tok(owner))
    assert r.status_code == 409 and r.get_json()["error"] == "owner_must_choose"
    r = client.post(f"/api/teams/{team.id}/leave", json={"new_owner_user_id": kid.id},
                    headers=_tok(owner))
    assert r.status_code == 400 and r.get_json()["error"] == "new_owner_not_a_member"
    r = client.delete("/api/me", json={"password": "x"}, headers=_tok(owner))
    assert r.status_code == 409 and r.get_json()["blocker_codes"] == ["team_owned"]
    r = client.post(f"/api/teams/{team.id}/leave", json={"new_owner_user_id": mate.id},
                    headers=_tok(owner))
    assert r.status_code == 200
    db.session.expire_all()
    assert db.session.get(Team, team.id).created_by_user_id == mate.id


def test_s1_with_the_policy_off_nobody_is_hidden_and_the_old_rule_holds(client, app, monkeypatch):
    owner, kid, team = _hidden_only_team("s1e")
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    r = client.post(f"/api/teams/{team.id}/leave", json={"delete_team": True}, headers=_tok(owner))
    assert r.status_code == 409 and r.get_json()["error"] == "owner_must_choose"
    assert _exists(Team, team.id)


# ── S-2: a locked child who owns a team with members ───────────────────────

def test_s2_a_locked_owner_can_delete_their_own_account(client, app):
    kid = _user("s2_kid_owner")
    teen = _user("s2_teen", band=appmod.AGE_TEEN)
    adult = _user("s2_adult")
    team = _team(kid, teen, adult)
    _lock(kid)
    kid_id = kid.id
    r = client.delete("/api/me", json={"password": "x"}, headers=_tok(kid))
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["deleted"] is True
    assert not _exists(User, kid_id)
    db.session.expire_all()
    assert db.session.get(Team, team.id).created_by_user_id == adult.id   # adult, not the older teen
    assert ModerationAction.query.filter_by(action="locked_child_deleted").count() == 0


def test_s2_with_no_adult_the_team_is_left_ownerless(client, app):
    kid = _user("s2b_kid_owner")
    teen = _user("s2b_teen", band=appmod.AGE_TEEN)
    team = _team(kid, teen)
    _lock(kid)
    r = client.delete("/api/me", json={"password": "x"}, headers=_tok(kid))
    assert r.status_code == 200, r.get_json()
    db.session.expire_all()
    t = db.session.get(Team, team.id)
    assert t is not None and t.created_by_user_id is None


def test_s2_an_adult_owner_still_chooses(client, app):
    adult = _user("s2c_adult_owner")
    mate = _user("s2c_mate")
    _team(adult, mate)
    r = client.delete("/api/me", json={"password": "x"}, headers=_tok(adult))
    assert r.status_code == 409 and r.get_json()["blocker_codes"] == ["team_owned"]


# ── S-3: the /admin first tap is a dry run ─────────────────────────────────

@pytest.mark.parametrize("body", [None, {}, {"confirm": "true"}, {"confirm": 1},
                                  {"confirm": "yes"}, {"confirm": False}, [True],
                                  {"confirmed": True}])
def test_s3_only_the_literal_confirm_true_deletes(client, app, body):
    kid = _user("s3_kid", band=appmod.AGE_CHILD, locked_days_ago=3)
    kw = {"headers": SECRET}
    if body is not None:
        kw["json"] = body
    r = client.post(f"/api/admin/locked-accounts/{kid.id}/delete", **kw)
    assert r.status_code == 200 and r.get_json()["dry_run"] is True, r.get_json()
    assert _exists(User, kid.id)
    assert ModerationAction.query.count() == 0


def test_s3_the_admin_page_first_tap_sends_exactly_an_empty_object(client, app):
    admin = (ROOT / "static" / "admin.html").read_text(encoding="utf-8")
    fn = admin[admin.index("function deleteLockedAccount("):]
    assert "JSON.stringify(confirmNow ? { confirm: true } : {})" in fn[:1200]
    kid = _user("s3_kid_tap", band=appmod.AGE_CHILD, locked_days_ago=3)
    r = client.post(f"/api/admin/locked-accounts/{kid.id}/delete", data="{}",
                    headers={**SECRET, "Content-Type": "application/json"})
    assert r.status_code == 200 and r.get_json()["dry_run"] is True
    assert _exists(User, kid.id)


# ── NITs ───────────────────────────────────────────────────────────────────

def test_n1_operator_deletion_refuses_while_the_policy_is_off(client, app, monkeypatch):
    kid = _user("n1_kid", band=appmod.AGE_CHILD, locked_days_ago=40)
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "off")
    r = client.post(f"/api/admin/locked-accounts/{kid.id}/delete", json={"confirm": True},
                    headers=SECRET)
    assert r.status_code == 409 and r.get_json()["error"] == "policy_off"
    assert _exists(User, kid.id)
    assert ModerationAction.query.count() == 0


def test_n7_the_lock_time_is_in_the_persons_own_export(client, app):
    kid = _user("n7_kid", band=appmod.AGE_CHILD, locked_days_ago=2)
    adult = _user("n7_adult")
    exp = client.get("/api/me/data", headers=_tok(kid)).get_json()["account"]
    assert exp["age_locked_at"] == db.session.get(User, kid.id).age_locked_at.isoformat()
    assert client.get("/api/me/data", headers=_tok(adult)).get_json()["account"]["age_locked_at"] is None


def test_n6_the_migration_backfill_writes_utc_on_postgresql():
    mig = next((ROOT / "migrations" / "versions").glob("b8e3f1c5d7a2*.py")).read_text(encoding="utf-8")
    assert "timezone('utc', now())" in mig
    assert "SET age_locked_at = CURRENT_TIMESTAMP" not in mig


# ── Review of b43a292 (REVIEW_STREAKFIT_KIDS_MODE_2026-11-17.md) ───────────
# The behaviour is proved in a browser by scripts/uicheck.py
# check_kids_mode_review_fixes (a UTC+ zone at a month boundary; Leave, Back
# and Forward on a flagged device; analytics fired on a flagged page). These
# pin the pieces that check depends on.

def _under13_js():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    return js[js.index("function _ageOn("):js.index("function _enterKidsModeOffer(")]


def test_b1_the_page_is_at_least_as_careful_as_the_server_about_the_date():
    fn = _under13_js()
    assert "getUTCFullYear()" in fn and "getUTCMonth()" in fn
    assert "getFullYear()" in fn and "getMonth()" in fn
    assert "return local < 13 || utc < 13;" in fn


@pytest.mark.parametrize("local,utc,expected", [
    ((2026, 12), (2026, 11), True),     # Tokyo, 1 Dec 05:00 = 30 Nov UTC: 13 locally, 12 by UTC
    ((2026, 11), (2026, 12), True),     # the other way round (west of UTC)
    ((2026, 12), (2026, 12), False),    # both say 13
    ((2026, 11), (2026, 11), True),     # both say 12
])
def test_b1_under_13_by_either_date_counts_as_under_13(local, utc, expected):
    """The same arithmetic as _isUnder13, against the server's own rule."""
    birth = (11, 2013)
    def under(year, month):
        return appmod._age_band_from_birth(*birth, today=appmod.date(year, month, 1)) == appmod.AGE_CHILD
    assert (under(*local) or under(*utc)) is expected


def test_b2_a_flagged_device_asks_for_the_password_before_opening_an_account():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "var GATED_DEVICE_ASKS_FOR_PASSWORD = true;" in js
    init = js[js.index("async function init()"):js.index("document.addEventListener('DOMContentLoaded', init);")]
    assert init.index("_accountNeedsPasswordHere()") < init.index("await loadDashboard()")
    assert "window.addEventListener('pageshow'" in js
    login = js[js.index("async function handleLogin("):js.index("async function handleRegister(")]
    assert "_markAdultHere(true)" in login
    kids = _code_only((ROOT / "static" / "kids.js").read_text(encoding="utf-8"))
    assert "sessionStorage.removeItem('sf_adult_here')" in kids
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="login-gated-note"' in html


def test_nd_the_streak_themed_fact_is_not_in_kids_mode(client):
    content = _embedded_content(_kids_page(client).get_data(as_text=True))
    texts = [d["text"] for d in content["discoveries"]]
    assert not any("breaks a habit" in t for t in texts)
    assert not any(re.search(r"\bstreak", t, re.I) for t in texts + content["jokes"])
    # Accounts still have it; only Kids mode leaves it out.
    assert any(i.get("id") == "SF-FCT-000062" for i in streakfit_content.SERVED)


def test_r1_a_tab_mark_counts_only_for_the_current_kids_mode_epoch():
    """Re-review R-1 (behaviour: uicheck check_kids_mode_review_fixes)."""
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    fn = js[js.index("function _adultConfirmedHere()"):js.index("function _markAdultHere(")]
    assert "var epoch = _kidsEpoch();" in fn and "=== 'e:' + epoch" in fn
    kids = _code_only((ROOT / "static" / "kids.js").read_text(encoding="utf-8"))
    assert "crypto.getRandomValues(rnd)" in kids and "localStorage.setItem(EPOCH_KEY" in kids
    assert "var EPOCH_KEY = 'sf_gate_epoch'" in kids     # not sf_kids_*: survives Delete


def test_r6_a_missing_epoch_never_validates_a_mark():
    """Re-review R-6 (behaviour: uicheck check_kids_mode_review_fixes)."""
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    fn = js[js.index("function _kidsEpoch()"):js.index("function _markAdultHere(")]
    assert "|| null" in fn and "if (!epoch) return false;" in fn and "'0'" not in fn
    assert "localStorage.removeItem('streakfit_token')" in fn      # epoch not saved: drop token
    for writer in ("function _enterKidsModeOffer(", "function openKidsMode("):
        body = js[js.index(writer):js.index("}", js.index(writer))]
        assert "_flagDeviceUnder13()" in body
    assert js.count("localStorage.setItem('sf_age_gate', '1')") == 1   # only in _flagDeviceUnder13
