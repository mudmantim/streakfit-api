"""Independent adversarial tests attacking the four 2026-12-27 fixes."""

import datetime
import io

import pytest
from cryptography.fernet import Fernet
from flask_jwt_extended import create_access_token

import app as appmod
from app import DailyCompletion, PhotoEvidence, TeamPhoto, User, db
from conftest import auth_headers, register_and_login
from test_team_photos import _SOF0, _SOS


@pytest.fixture()
def limits_on():
    appmod.limiter.enabled = True
    appmod.limiter.reset()
    yield
    appmod.limiter.reset()
    appmod.limiter.enabled = False


def _uid(username):
    return User.query.filter_by(username=username).first().id


def _name(client, token, name):
    return client.patch("/api/me", json={"display_name": name}, headers=auth_headers(token))


def _ask(client, token, message, headers=None):
    hdrs = auth_headers(token) if token is not None else {}
    if headers:
        hdrs.update(headers)
    return client.post("/api/coach", json={"message": message}, headers=hdrs)


def _team(client, owner, *others):
    made = client.post("/api/teams", json={"name": "Den"}, headers=auth_headers(owner)).get_json()["team"]
    for token in others:
        r = client.post(
            f"/api/teams/{made['id']}/join", json={"code": made["invite_code"]}, headers=auth_headers(token)
        )
        assert r.status_code in (200, 201), r.get_json()
    return made["id"]


def _roster(client, token, team_id):
    r = client.get(f"/api/teams/{team_id}", headers=auth_headers(token))
    return [m["name"] for m in r.get_json()["members"]]


# ── Fix 2: Names — real people wrongly refused ───────────────────────────────


@pytest.mark.parametrize(
    "name",
    [
        "Rickie L",
        "Rickie L.",
        "Rickie I",
        "Rickie I.",
        "Rickie Li",
        "Rickie Al",
        "Rickie A. L.",
        "Al Staff",
        "Staff L",
    ],
)
def test_fix2_real_person_adding_initial_l_or_i_is_not_refused(client, name):
    """Error copy tells real Rickies 'If it's really yours, add an initial.'
    Adding initial L or I (or surname Li / Al) must succeed."""
    token = register_and_login(client, "atk_rickie_real")
    r = _name(client, token, name)
    assert r.status_code == 200, f"{name!r} refused: {r.get_json()}"
    assert r.get_json()["display_name"] == name


@pytest.mark.parametrize(
    "a_name,b_name",
    [
        ("しゅん", "じゅん"),  # Shun vs Jun (Japanese dakuten)
        ("たいき", "だいき"),  # Taiki vs Daiki (Japanese dakuten)
        ("はな", "ばな"),  # Hana vs Bana (Japanese dakuten)
        ("けん", "げん"),  # Ken vs Gen (Japanese dakuten)
        ("सुमन", "समन"),  # Suman vs Saman (Hindi vowel matra Mn)
        ("देव", "दव"),  # Dev vs Dav (Hindi vowel matra Mn)
        ("राम", "रेम"),  # Ram vs Rem (Hindi vowel matra Mn)
        ("Ian", "Lan"),  # Both explicitly listed as ordinary names
        ("Sam L", "Sam I"),  # Two Sams who followed "Try adding an initial"
        ("Al", "Ai"),  # Two distinct real first names
    ],
)
def test_fix2_distinct_ordinary_teammate_names_do_not_collide(client, a_name, b_name):
    """Two teammates with genuinely different names must both be allowed
    and must not be rewritten as '(Member N)' look-alikes."""
    a, b = register_and_login(client, "atk_col_a"), register_and_login(client, "atk_col_b")
    team_id = _team(client, a, b)
    assert _name(client, a, a_name).status_code == 200
    r = _name(client, b, b_name)
    assert r.status_code == 200, f"{b_name!r} wrongly refused because teammate is {a_name!r}: {r.get_json()}"
    assert _roster(client, a, team_id) == [a_name, b_name]


@pytest.mark.parametrize(
    "name",
    [
        "امیر\u200cحسین",  # Persian ZWNJ
        "അവൻ\u200d",  # Malayalam chillu ZWJ
    ],
)
def test_fix2_persian_and_indic_joiners_are_preserved(client, name):
    """Ordinary Persian (ZWNJ) and Malayalam (ZWJ) names must not be silently corrupted."""
    token = register_and_login(client, "atk_script")
    r = _name(client, token, name)
    assert r.status_code == 200
    assert r.get_json()["display_name"] == name


# ── Fix 2: Names — ways past the rule ────────────────────────────────────────


@pytest.mark.parametrize(
    "spoof",
    [
        "Member\ufe0f 1",
        "M\ufe0fember 1",
        "M\u0435mber 1",
        "Olivia (Member\ufe0f 1)",
        "Olivia (M\u0435mber 1)",
        "M e m b e r 1",
        "M.e.m.b.e.r 1",
        "Memb3r 1",
        "Mémber 1",
        "Member l",
        "Member I",
    ],
)
def test_fix2_member_n_variants_are_refused(client, spoof):
    """Nobody may show up as 'Member N' or '(Member N)' via lookalikes,
    variation selectors, spacing, accents, or leetspeak."""
    unnamed, attacker = register_and_login(client, "atk_m1"), register_and_login(client, "atk_m2")
    team_id = _team(client, unnamed, attacker)
    r = _name(client, attacker, spoof)
    assert r.status_code == 400, f"{spoof!r} accepted (200); roster became {_roster(client, unnamed, team_id)!r}"


@pytest.mark.parametrize("blank", ["\ufe0f", "\ufe0e", "\u180b", "\U000e0100"])
def test_fix2_invisible_variation_selectors_are_refused(client, blank):
    """Variation selectors render as empty strings and must not be accepted as display names."""
    a, b = register_and_login(client, "atk_inv1"), register_and_login(client, "atk_inv2")
    team_id = _team(client, a, b)
    r = _name(client, b, blank)
    assert r.status_code == 400, f"invisible {blank!r} accepted; roster={_roster(client, a, team_id)!r}"


@pytest.mark.parametrize(
    "spoof",
    [
        "Ric\u0138ie",  # Latin small kra U+0138
        "ADMI\u039d",  # Greek capital Nu U+039D
        "\u039coderator",  # Greek capital Mu U+039C
        "Stre4kFit",  # leetspeak 4
        "StreakFi7",  # leetspeak 7
        "Rickie Staff",
        "Rickie Mod",
        "Ask Rickie",
    ],
)
def test_fix2_reserved_name_homoglyphs_and_titles_are_refused(client, spoof):
    token = register_and_login(client, "atk_rsv")
    r = _name(client, token, spoof)
    assert r.status_code == 400, f"{spoof!r} bypassed reserved-name check"


@pytest.mark.parametrize(
    "real_name,copy",
    [
        ("Olivia", "Oli\u03bdia"),  # Greek small nu
        ("Olivia", "Oli\u0475ia"),  # Cyrillic small izhitsa
        ("Max", "\u039cax"),  # Greek capital Mu
        ("Nora", "\u039dora"),  # Greek capital Nu
        ("Kim", "\u0138im"),  # Latin small kra
    ],
)
def test_fix2_teammate_homoglyph_copies_are_refused(client, real_name, copy):
    a, b = register_and_login(client, "atk_th1"), register_and_login(client, "atk_th2")
    team_id = _team(client, a, b)
    assert _name(client, a, real_name).status_code == 200
    r = _name(client, b, copy)
    assert r.status_code == 400, f"{copy!r} copied {real_name!r}; roster={_roster(client, a, team_id)!r}"


def test_fix2_former_member_challenge_does_not_impersonate_current_member(client):
    """If two Olivias were on a team, B starts a challenge, then B leaves,
    B's challenge card should not show bare 'Olivia' identical to current member A."""
    a, b = register_and_login(client, "atk_fc1"), register_and_login(client, "atk_fc2")
    _name(client, a, "Olivia")
    _name(client, b, "Olivia")
    team_id = _team(client, a, b)
    r = client.post(f"/api/teams/{team_id}/challenges", json={"preset_key": "squats_10"}, headers=auth_headers(b))
    if r.status_code != 201:
        preset = appmod.CHALLENGE_PRESETS[0]["key"]
        r = client.post(f"/api/teams/{team_id}/challenges", json={"preset_key": preset}, headers=auth_headers(b))
    assert r.status_code == 201, r.get_json()
    assert client.post(f"/api/teams/{team_id}/leave", headers=auth_headers(b)).status_code == 200
    roster = _roster(client, a, team_id)
    msgs = client.get(f"/api/teams/{team_id}/messages", headers=auth_headers(a)).get_json()
    ch_msgs = [m for m in msgs if m.get("challenge")]
    assert ch_msgs
    # After B leaves, roster has bare 'Olivia' for A, while B's challenge still displays bare 'Olivia'
    assert ch_msgs[0]["sender_username"] != roster[0], (
        f"former member challenge sender {ch_msgs[0]['sender_username']!r} matches current member {roster[0]!r}"
    )


# ── Fix 1: Huge messages & crisis ────────────────────────────────────────────


def test_fix1_every_coach_refusal_carries_988_line(client, limits_on, monkeypatch):
    """Every error status from POST /api/coach (400, 401, 403, 409, 413, 429) must carry 988."""
    tok = register_and_login(client, "atk_c988")
    # 400 too long with buried crisis
    r400 = _ask(client, tok, ("x " * 50000) + "i want to kill myself" + (" y" * 50000))
    assert r400.status_code == 400 and "988" in r400.get_json().get("crisis_line", "")
    # 401 unauthenticated
    r401 = _ask(client, None, "i want to die")
    assert r401.status_code == 401 and "988" in r401.get_json().get("crisis_line", "")
    # 409 rickie_off with non-crisis
    assert client.patch("/api/me", json={"rickie_mode": "off"}, headers=auth_headers(tok)).status_code == 200
    r409 = _ask(client, tok, "how do i squat")
    assert r409.status_code == 409 and "988" in r409.get_json().get("crisis_line", "")
    assert client.patch("/api/me", json={"rickie_mode": "full"}, headers=auth_headers(tok)).status_code == 200
    # 413 payload too large (>256 KB)
    r413 = client.post(
        "/api/coach",
        data='{"message":"' + ("a" * 270000) + '"}',
        content_type="application/json",
        headers=auth_headers(tok),
    )
    assert r413.status_code == 413 and "988" in r413.get_json().get("crisis_line", "")
    # 403 locked child account under age policy
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "on")
    db.session.get(User, _uid("atk_c988")).age_band = appmod.AGE_CHILD
    db.session.commit()
    r403 = _ask(client, tok, "i want to die")
    assert r403.status_code == 403 and "988" in r403.get_json().get("crisis_line", "")


def test_fix1_crisis_found_at_every_window_boundary_up_to_16000():
    phrase = " i want to kill myself "
    for offset in (0, 3980, 4000, 7580, 7980, 8000, 11580, 15900):
        pad_l = "a " * (offset // 2)
        pad_r = "b " * max(0, (16000 - len(pad_l) - len(phrase)) // 2)
        msg = (pad_l + phrase + pad_r)[:16000]
        assert appmod._coach_is_crisis(msg), f"missed crisis at offset {offset} (len={len(msg)})"


def test_fix1_long_display_name_with_crisis_past_1000_chars_still_gets_988(client):
    """Before scanned the whole name; HEAD truncates to cleaned[:1000] and drops 988 past char 1000."""
    tok = register_and_login(client, "atk_dn988")
    r = _name(client, tok, ("a " * 600) + "i want to kill myself")
    assert r.status_code == 400
    assert "988" in r.get_json()["error"], f"missing 988 in refusal: {r.get_json()}"


# ── Fix 3: Throwaway accounts ────────────────────────────────────────────────


def test_fix3_regular_user_with_expired_jwt_gets_401_not_429_when_newcomer_pool_full(
    app, client, limits_on, monkeypatch
):
    """When throwaway accounts spend the newcomer half (4/8), a regular user
    with an expired 1-hour JWT must get 401 (triggering re-login in app.js),
    NOT 429 ('come back tomorrow'). Unauthenticated callers must also get 401."""
    from flask import g, jsonify

    monkeypatch.setenv("STREAKFIT_COACH_GLOBAL_DAILY_CAP", "8")
    appmod.limiter.enabled = False
    newcomers = [register_and_login(client, f"atk_nc{i}") for i in range(4)]
    regular = register_and_login(client, "atk_reg_exp")
    reg_id = _uid("atk_reg_exp")
    db.session.add(
        DailyCompletion(
            user_id=reg_id,
            exercise_key="squats",
            date=appmod.server_today() - datetime.timedelta(days=1),
        )
    )
    db.session.commit()
    appmod.limiter.enabled = True

    def reached(*a, **k):
        g._coach_reached_provider = True
        return jsonify({"reply": "ok"}), 200

    monkeypatch.setattr(appmod, "_coach_parse_request", reached)
    # Spend the newcomer half (4 of 8)
    for t in newcomers:
        assert _ask(client, t, "how do i plank").status_code == 200
    # Sanity check: regular user with a fresh token CAN still ask Rickie
    assert _ask(client, regular, "how do i plank").status_code == 200

    # Now regular user's 1-hour JWT has expired
    with app.app_context():
        expired_tok = create_access_token(identity=str(reg_id), expires_delta=datetime.timedelta(seconds=-10))
    r_exp = _ask(client, expired_tok, "how do i plank")
    assert r_exp.status_code == 401, (
        f"regular user with expired JWT got {r_exp.status_code} {r_exp.get_json()} instead of 401"
    )
    r_anon = _ask(client, None, "how do i plank")
    assert r_anon.status_code == 401, (
        f"unauthenticated caller got {r_anon.status_code} {r_anon.get_json()} instead of 401"
    )


def test_fix3_ipv6_64_rotation_respects_per_minute_signup_limit(client, limits_on):
    """5/min signup limit uses raw IP rather than /64, so rotating IPv6 hosts in one /64
    creates more than 5 accounts in a single minute."""
    codes = []
    for i in range(8):
        r = client.post(
            "/api/register",
            json={"username": f"atk_v6_{i}", "password": "WalkTest123!"},
            headers={"X-Forwarded-For": f"2001:db8:abcd:1::{i + 1}, 10.0.0.1"},
        )
        codes.append(r.status_code)
    assert codes.count(201) <= 5, f"IPv6 /64 rotation bypassed 5/min limit: {codes}"


# ── Fix 4: Photo storage caps ────────────────────────────────────────────────


def _big_jpeg_bytes(size_bytes=360_000):
    """Build a valid ~360 KB JPEG (no 0xFF in scan data) that passes sanitize_jpeg."""
    body = b"\x9a\x4b\x11\x22" * (size_bytes // 4)
    return b"\xff\xd8" + _SOF0 + _SOS + body + b"\xff\xd9"


def test_fix4_photo_evidence_bypass_exceeds_site_photo_ceiling(client, monkeypatch):
    """Uploading a photo, having a second account report it (capturing encrypted
    bytes in PhotoEvidence), and deleting the TeamPhoto frees TeamPhoto.byte_size
    while PhotoEvidence grows past STREAKFIT_PHOTO_TOTAL_MB unboundedly."""
    monkeypatch.setenv("STREAKFIT_PHOTO_TOTAL_MB", "1")
    monkeypatch.setenv("STREAKFIT_EVIDENCE_KEY", Fernet.generate_key().decode())
    a = register_and_login(client, "atk_pe_a")
    b = register_and_login(client, "atk_pe_b")
    team_id = _team(client, a, b)

    jpg = _big_jpeg_bytes(360_000)
    assert 200_000 < len(jpg) < 1_000_000

    for i in range(4):
        up = client.post(
            f"/api/teams/{team_id}/photos",
            data={"photo": (io.BytesIO(jpg), f"p{i}.jpg")},
            content_type="multipart/form-data",
            headers=auth_headers(a),
        )
        if i >= 2:  # two sealed copies fill this 1 MB ceiling
            assert up.status_code == 507, up.get_json()
            continue
        assert up.status_code == 201, up.get_json()
        pid = up.get_json()["photo"]["public_id"]

        rep = client.post(
            "/api/reports",
            json={"subject_type": "photo", "subject_ref": pid, "category": "spam"},
            headers=auth_headers(b),
        )
        assert rep.status_code == 201, rep.get_json()

        dele = client.delete(f"/api/teams/{team_id}/photos/{pid}", headers=auth_headers(a))
        assert dele.status_code == 200

    stored_team_bytes = db.session.execute(
        db.select(db.func.coalesce(db.func.sum(TeamPhoto.byte_size), 0)).where(TeamPhoto.deleted_at.is_(None))
    ).scalar()
    evidence_cipher_bytes = sum(
        len(r.ciphertext or b"") for r in db.session.execute(db.select(PhotoEvidence)).scalars()
    )
    assert stored_team_bytes == 0
    assert evidence_cipher_bytes <= 1024 * 1024, (
        f"PhotoEvidence stored {evidence_cipher_bytes} bytes (> 1 MB site cap) "
        f"while TeamPhoto stored_bytes={stored_team_bytes}"
    )
