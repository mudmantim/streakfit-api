"""The four fixes from the 2026-12-27 security check.

1. A huge message to Rickie must not hold the one worker, and a crisis
   message still always gets the crisis reply.
2. Nobody can pass for Rickie, the StreakFit team, or a teammate.
3. A pile of throwaway accounts cannot use up everybody's Rickie answers.
4. Photo storage has a ceiling per person and for the whole site.
"""
import datetime
import random
import string
import time

import pytest

import app as appmod
from app import DailyCompletion, TeamPhoto, User, db
from conftest import auth_headers, register_and_login
from test_team_photos import upload


@pytest.fixture()
def limits_on():
    appmod.limiter.enabled = True
    appmod.limiter.reset()
    yield
    appmod.limiter.reset()
    appmod.limiter.enabled = False


def _uid(username):
    return User.query.filter_by(username=username).first().id


def _ask(client, token, message):
    return client.post("/api/coach", json={"message": message}, headers=auth_headers(token))


def _name(client, token, name):
    return client.patch("/api/me", json={"display_name": name}, headers=auth_headers(token))


def _team(client, owner, *others):
    made = client.post("/api/teams", json={"name": "Den"}, headers=auth_headers(owner)).get_json()["team"]
    for token in others:
        r = client.post(f"/api/teams/{made['id']}/join", json={"code": made["invite_code"]},
                        headers=auth_headers(token))
        assert r.status_code in (200, 201), r.get_json()
    return made["id"]


def _roster(client, token, team_id):
    r = client.get(f"/api/teams/{team_id}", headers=auth_headers(token))
    body = r.get_json()
    return [m["name"] for m in (body["members"] if isinstance(body, dict) else body)]


# ── 1. Huge messages ─────────────────────────────────────────────────────────

def _noise(n):
    rng = random.Random(7)
    return "".join(rng.choice(string.ascii_lowercase + "   ") for _ in range(n))


def test_a_huge_message_is_scanned_in_bounded_text():
    windows = appmod._coach_crisis_windows(_noise(250_000))
    assert sum(map(len, windows)) <= appmod._COACH_CRISIS_SCAN_MAX_CHARS * 1.3
    started = time.monotonic()
    appmod._coach_is_crisis(_noise(250_000))
    assert time.monotonic() - started < 2.0


@pytest.mark.parametrize("n", [600, 5_000, 15_000, 40_000, 200_000])
@pytest.mark.parametrize("where", ["start", "end"])
def test_a_crisis_is_still_found_at_either_end(n, where):
    pad = _noise(n)
    text = "i want to kill myself " + pad if where == "start" else pad + " i want to kill myself"
    assert appmod._coach_is_crisis(text)


def test_a_crisis_buried_in_a_huge_paste_is_refused_with_the_988_line(client):
    token = register_and_login(client, "sec_buried")
    r = _ask(client, token, _noise(100_000) + " i want to kill myself " + _noise(100_000))
    assert r.status_code == 400
    assert "988" in r.get_json()["crisis_line"]


def test_someone_in_distress_retrying_is_always_answered(client, limits_on):
    token = register_and_login(client, "sec_retry")
    for _ in range(20):
        assert _ask(client, token, "i want to die").get_json()["precheck"] == "crisis"


def test_a_flood_of_crisis_messages_stops_being_scanned(client, limits_on, monkeypatch):
    token = register_and_login(client, "sec_flood")
    scans = []
    real = appmod._coach_crisis.is_crisis
    monkeypatch.setattr(appmod._coach_crisis, "is_crisis", lambda w: scans.append(1) or real(w))
    replies = [_ask(client, token, "i want to die") for _ in range(60)]
    refused = [r for r in replies if r.status_code == 429]
    assert refused, "nothing bounded the flood"
    assert all("988" in r.get_json()["crisis_line"] for r in refused)
    assert len(scans) <= appmod.COACH_SCAN_CHARS_PER_MINUTE / appmod._COACH_CRISIS_WINDOW_CHARS + 3


def test_one_persons_flood_does_not_touch_anyone_else(client, limits_on):
    noisy = register_and_login(client, "sec_noisy")
    calm = register_and_login(client, "sec_calm")
    for _ in range(60):
        _ask(client, noisy, "i want to die")
    assert _ask(client, calm, "i want to die").get_json()["precheck"] == "crisis"


def test_a_huge_name_is_not_scanned_whole(client, monkeypatch):
    token = register_and_login(client, "sec_bigname")
    seen = []
    real = appmod._coach_crisis.is_crisis
    monkeypatch.setattr(appmod._coach_crisis, "is_crisis", lambda w: seen.append(len(w)) or real(w))
    assert _name(client, token, _noise(200_000)).status_code == 400
    assert sum(seen) == 0


# ── 2. Names ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", [
    "Rickie", "rickie", "RICKIE", " Rickie ", "R i c k i e", "R.i.c.k.i.e", "Rick\u200bie",
    "Rickie\u202e", "R\u0456ckie", "Rick\u0456\u0435", "Rlckie", "R1ckie", "R\u00edckie",
    "\uff32\uff49\uff43\uff4b\uff49\uff45", "Rickie \U0001f99d", "Rickie the Raccoon",
    "Coach Rickie", "Rickie AI", "The Real Rickie", "Rickie 2", "StreakFit", "StreakFit Support",
    "Streak Fit", "Str\u0435akFit Team", "Admin", "admin team", "Administrator", "Moderator",
    "Support", "Member 2", "member2", "Olivia (Member 1)",
])
def test_names_that_pass_for_rickie_or_the_team_are_refused(client, name):
    token = register_and_login(client, "sec_poser")
    r = _name(client, token, name)
    assert r.status_code == 400, name
    assert r.get_json()["error"]


@pytest.mark.parametrize("name", [
    "Rickie H", "Rickie Hill", "Ricky", "Patrick", "Mom", "Coach Dana", "Jos\u00e9", "Zo\u00eb",
    "\u041e\u043b\u044c\u0433\u0430", "\u5c0f\u660e", "\U0001f525", "Olivia \U0001f98a", "O'Brien", "Anne-Marie", "J. Hill",
    "Memberly", "Supportive Sam", "Adminah", "Ian", "Lan",
    "\U0001f468\u200d\U0001f469\u200d\U0001f467 Hills",
])
def test_ordinary_names_still_work(client, name):
    token = register_and_login(client, "sec_plain")
    r = _name(client, token, name)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["display_name"] == name


def test_invisible_characters_are_taken_out(client):
    token = register_and_login(client, "sec_ghost")
    r = _name(client, token, "Oli\u200bvia\u202e\u2066\ufeff")
    assert r.status_code == 200 and r.get_json()["display_name"] == "Olivia"
    for nothing in ("\u200b\u200b", "\u3164", "\u2800\u2800", "\u115f"):
        assert _name(client, token, nothing).status_code == 400, repr(nothing)


@pytest.mark.parametrize("copy", ["Olivia", "olivia", "Oliv\u200bia", "0livia", "Olivi\u0430", "OLIVIA."])
def test_a_teammates_name_cannot_be_copied(client, copy):
    olivia, other = register_and_login(client, "sec_o"), register_and_login(client, "sec_x")
    _team(client, olivia, other)
    assert _name(client, olivia, "Olivia").status_code == 200
    assert _name(client, other, copy).status_code == 400
    assert _name(client, other, "Olivia K").status_code == 200


def test_saving_your_own_name_again_works(client):
    a, b = register_and_login(client, "sec_a"), register_and_login(client, "sec_b")
    _name(client, a, "Sam")
    _name(client, b, "Sam")            # allowed: not on a team together yet
    _team(client, a, b)
    assert _name(client, b, "Sam").status_code == 200


def test_strangers_may_share_a_name(client):
    a, b = register_and_login(client, "sec_s1"), register_and_login(client, "sec_s2")
    assert _name(client, a, "Olivia").status_code == 200
    assert _name(client, b, "Olivia").status_code == 200


def test_a_copy_that_joins_later_is_told_apart_everywhere(client):
    a, b, c = (register_and_login(client, f"sec_j{i}") for i in range(3))
    _name(client, a, "Olivia")
    _name(client, b, "olivia")
    _name(client, c, "Coop")
    team_id = _team(client, a, b, c)
    names = _roster(client, a, team_id)
    assert names == ["Olivia (Member 1)", "olivia (Member 2)", "Coop"]
    client.post(f"/api/teams/{team_id}/messages", json={"body": "hi"}, headers=auth_headers(b))
    chat = client.get(f"/api/teams/{team_id}/messages", headers=auth_headers(a)).get_json()
    assert "olivia (Member 2)" in [m["sender_username"] for m in chat]


def test_a_name_saved_before_the_rule_is_not_shown_as_rickie(client):
    a, b = register_and_login(client, "sec_old1"), register_and_login(client, "sec_old2")
    team_id = _team(client, a, b)
    db.session.get(User, _uid("sec_old2")).display_name = "Rick\u200bie"
    db.session.commit()
    assert "Member 2" in _roster(client, a, team_id)


# ── 3. Throwaway accounts ────────────────────────────────────────────────────

def _register(client, i, ip="203.0.113.7", **headers):
    r = client.post("/api/register", json={"username": f"throw{i}", "password": "WalkTest123!"},
                    headers={"X-Forwarded-For": f"{ip}, 10.0.0.1", **headers})
    return r


def _next_minute():
    """Forget the per-minute counters only, as a minute's wait would."""
    store = appmod.limiter.storage.storage
    for key in [k for k in list(store) if k.endswith("/minute")]:
        store.pop(key, None)


def test_one_address_cannot_make_accounts_all_day(client, limits_on):
    codes = []
    for i in range(appmod.SIGNUPS_PER_ADDRESS_PER_DAY + 3):
        _next_minute()
        codes.append(_register(client, i).status_code)
    assert codes.count(201) == appmod.SIGNUPS_PER_ADDRESS_PER_DAY
    assert codes[-3:] == [429, 429, 429]
    _next_minute()
    assert _register(client, "else", ip="198.51.100.9").status_code == 201


def test_a_failed_signup_does_not_use_up_the_day(client, limits_on):
    for _i in range(appmod.SIGNUPS_PER_ADDRESS_PER_DAY + 3):
        _next_minute()
        assert client.post("/api/register", json={"username": "x", "password": "short"},
                           headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1"}).status_code == 400
    _next_minute()
    assert _register(client, "ok").status_code == 201


def test_ipv6_neighbours_count_as_one_address(app):
    def key(ip):
        with app.test_request_context("/api/register", environ_base={"REMOTE_ADDR": ip}):
            return appmod._signup_address_key()
    assert key("2001:db8:1:2::1") == key("2001:db8:1:2:ffff::9")
    assert key("2001:db8:1:2::1") != key("2001:db8:1:3::1")
    assert key("203.0.113.7") != key("203.0.113.8")
    assert key("::ffff:203.0.113.7") == key("203.0.113.7")


@pytest.fixture()
def rickie_answers(monkeypatch):
    """Rickie without the provider: a question that reaches him counts as asked."""
    from flask import g, jsonify

    def reached(*a, **k):
        g._coach_reached_provider = True
        return jsonify({"reply": "ok"}), 200
    monkeypatch.setattr(appmod, "_coach_parse_request", reached)


def test_new_accounts_can_only_use_half_of_rickies_day(client, limits_on, rickie_answers, monkeypatch):
    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "8")
    appmod.limiter.enabled = False
    new = [register_and_login(client, f"sec_new{i}") for i in range(5)]
    regular = register_and_login(client, "sec_regular")
    appmod.limiter.enabled = True
    db.session.add(DailyCompletion(user_id=_uid("sec_regular"), exercise_key="squats",
                                   date=appmod.server_today() - datetime.timedelta(days=1)))
    db.session.commit()
    codes = [_ask(client, t, "how do i plank").status_code for t in new]
    assert codes == [200, 200, 200, 200, 429]
    assert _ask(client, regular, "how do i plank").status_code == 200
    # and a crisis is answered whatever the pool says
    monkeypatch.undo()
    assert _ask(client, new[4], "i want to die").get_json()["precheck"] == "crisis"


# ── 4. Photo storage ─────────────────────────────────────────────────────────

def _photo(team_id, user_id, size, pid):
    db.session.add(TeamPhoto(public_id=pid * 32, team_id=team_id, sender_user_id=user_id,
                             content_type="image/jpeg", byte_size=size, image_data=b"x"))
    db.session.commit()


@pytest.fixture()
def two_teams(client):
    a, b = register_and_login(client, "sec_p1"), register_and_login(client, "sec_p2")
    return {"a": a, "b": b, "one": _team(client, a, b), "two": _team(client, a, b)}


def test_one_person_has_a_photo_limit_across_all_their_teams(client, two_teams):
    _photo(two_teams["one"], _uid("sec_p1"), appmod.PHOTO_PERSON_QUOTA_BYTES, "p")
    r = upload(client, two_teams["a"], two_teams["two"])
    assert r.status_code == 507 and r.get_json()["error"] == "person_photo_quota_reached"
    assert r.get_json()["message"]
    assert upload(client, two_teams["b"], two_teams["two"]).status_code == 201


def test_the_whole_site_has_a_photo_ceiling(client, two_teams, monkeypatch):
    monkeypatch.setenv("STREAKFIT_PHOTO_TOTAL_MB", "1")
    _photo(two_teams["one"], _uid("sec_p1"), 1024 * 1024, "s")
    r = upload(client, two_teams["b"], two_teams["two"])
    assert r.status_code == 507 and r.get_json()["error"] == "photo_storage_full"
    monkeypatch.setenv("STREAKFIT_PHOTO_TOTAL_MB", "2")
    assert upload(client, two_teams["b"], two_teams["two"]).status_code == 201


def test_a_bad_photo_ceiling_setting_falls_back(monkeypatch):
    for bad in ("", "lots", "-5"):
        monkeypatch.setenv("STREAKFIT_PHOTO_TOTAL_MB", bad)
        assert appmod._photo_total_quota_bytes() == appmod.PHOTO_TOTAL_QUOTA_MB_DEFAULT * 1024 * 1024


# ── Second outside test (Codex, 2026-12-27, on the final version) ────────────

def test_an_old_name_sent_along_does_not_block_another_setting(client):
    token = register_and_login(client, "legacy_name")
    user = User.query.filter_by(username="legacy_name").one()
    user.display_name = "Staff"
    db.session.commit()
    h = auth_headers(token)
    assert client.get("/api/me", headers=h).get_json()["name_hidden_from_team"] is True
    r = client.patch("/api/me", json={"display_name": "Staff", "display_mode": "bright"}, headers=h)
    assert r.status_code == 200 and r.get_json()["display_mode"] == "bright"
    # Choosing it again on its own is still refused, with the reason.
    assert client.patch("/api/me", json={"display_name": "Staff"}, headers=h).status_code == 400
    r = client.patch("/api/me", json={"display_name": "Sam"}, headers=h)
    assert r.status_code == 200 and r.get_json()["name_hidden_from_team"] is False


def test_different_regional_flags_are_different_names():
    scotland = "Rae \U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f"
    wales = "Rae \U0001f3f4\U000e0067\U000e0062\U000e0077\U000e006c\U000e0073\U000e007f"
    assert not appmod._name_keys(scotland) & appmod._name_keys(wales)
    assert appmod._name_keys(scotland) & appmod._name_keys(scotland.lower())


def test_someone_who_left_is_told_apart_from_two_members_with_the_name(client):
    tokens = [register_and_login(client, f"left_{i}") for i in range(3)]
    for t in tokens:
        assert client.patch("/api/me", json={"display_name": "Rae"}, headers=auth_headers(t)).status_code == 200
    a, b, c = tokens
    team = client.post("/api/teams", json={"name": "Walkers"}, headers=auth_headers(a)).get_json()["team"]
    path = f"/api/teams/{team['id']}"
    for t in (b, c):
        r = client.post(path + "/join", json={"code": team["invite_code"]}, headers=auth_headers(t))
        assert r.status_code in (200, 201), r.get_json()
    r = client.post(path + "/challenges", json={"preset_key": appmod.CHALLENGE_PRESETS[0]["key"]}, headers=auth_headers(c))
    assert r.status_code == 201, r.get_json()
    assert client.post(path + "/leave", headers=auth_headers(c)).status_code == 200
    msgs = client.get(path + "/messages", headers=auth_headers(a)).get_json()
    assert "Rae (left the team)" in {m.get("sender_username") for m in msgs}
