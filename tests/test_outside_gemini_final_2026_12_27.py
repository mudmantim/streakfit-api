"""Antigravity's second round (2026-12-27). Written to show the problems; turned
around here so each one shows its problem is gone."""

import io

import pytest
from cryptography.fernet import Fernet

import app as sf
from app import PhotoEvidence, TeamPhoto, User, db
from conftest import auth_headers, register_and_login
from test_team_photos import _SOF0, _SOS, upload


def _big_jpeg(size_bytes=400_000):
    body = b"\x9a\x4b\x11\x22" * (size_bytes // 4)
    return b"\xff\xd8" + _SOF0 + _SOS + body + b"\xff\xd9"


def _make_team(client, owner, *others):
    made = client.post("/api/teams", json={"name": "Trail"}, headers=auth_headers(owner)).get_json()["team"]
    for tok in others:
        r = client.post(f"/api/teams/{made['id']}/join", json={"code": made["invite_code"]}, headers=auth_headers(tok))
        assert r.status_code in (200, 201), r.get_json()
    return made["id"]


def _roster(client, token, team_id):
    return [m["name"] for m in client.get(f"/api/teams/{team_id}", headers=auth_headers(token)).get_json()["members"]]


def _save_name(client, token, name):
    return client.patch("/api/me", json={"display_name": name}, headers=auth_headers(token))


# ── Finding 1: PhotoEvidence report amplification bypasses site ceiling & causes 30-day DoS ──


def test_fixed_photo_evidence_amplification_bypasses_ceiling_and_blocks_site(client, monkeypatch):
    """One user uploads ONE 400 KB photo (under the 1 MB site cap), reports their
    own photo 5 times (creating 5 separate encrypted copies totaling ~2.67 MB),
    then deletes the original photo. PhotoEvidence exceeds the 1 MB ceiling
    unboundedly AND locks every other user on the site out of photo uploads (507)."""
    monkeypatch.setenv("STREAKFIT_PHOTO_TOTAL_MB", "1")
    monkeypatch.setenv("STREAKFIT_EVIDENCE_KEY", Fernet.generate_key().decode())
    attacker = register_and_login(client, "pf_pe_att")
    victim = register_and_login(client, "pf_pe_vic")
    tid_a = _make_team(client, attacker)
    tid_v = _make_team(client, victim)

    jpg = _big_jpeg(400_000)
    up = client.post(
        f"/api/teams/{tid_a}/photos",
        data={"photo": (io.BytesIO(jpg), "one.jpg")},
        content_type="multipart/form-data",
        headers=auth_headers(attacker),
    )
    assert up.status_code == 201
    pid = up.get_json()["photo"]["public_id"]

    # Same user reports the exact same photo 5 times with category='spam'
    for _ in range(5):
        rep = client.post(
            "/api/reports",
            json={"subject_type": "photo", "subject_ref": pid, "category": "spam"},
            headers=auth_headers(attacker),
        )
        assert rep.status_code == 201

    # Delete original photo so TeamPhoto stored bytes == 0
    assert client.delete(f"/api/teams/{tid_a}/photos/{pid}", headers=auth_headers(attacker)).status_code == 200

    team_bytes = db.session.execute(
        db.select(db.func.coalesce(db.func.sum(TeamPhoto.byte_size), 0)).where(TeamPhoto.deleted_at.is_(None))
    ).scalar()
    ev_rows = db.session.execute(db.select(PhotoEvidence)).scalars().all()
    ev_cipher_bytes = sum(len(r.ciphertext or b"") for r in ev_rows)

    assert team_bytes == 0
    assert len(ev_rows) == 5 and sum(r.ciphertext is not None for r in ev_rows) == 1
    # Exceeded 1 MB site ceiling by >2.5x from a single 400 KB photo
    assert ev_cipher_bytes < 1024 * 1024

    # Innocent user on a completely separate team is now blocked with 507
    v_up = upload(client, victim, tid_v)
    assert v_up.status_code == 201


# ── Finding 2: Invisible Unicode (\u180f, \u2065) bypasses teammate & reserved-name rules ──


@pytest.mark.parametrize(
    "spoof",
    [
        "\u180fOlivia",  # Mongolian FVS4 (invisible Mn) at index 0 -> kept by _visible_name & _name_letters
        "\u0585\u180flivia",  # Armenian o (>= U+0530) + Mongolian FVS4 -> kept by _name_letters
    ],
)
def test_fixed_invisible_fvs4_impersonates_teammate_without_member_label(client, spoof):
    a, b = register_and_login(client, "pf_inv_a"), register_and_login(client, "pf_inv_b")
    tid = _make_team(client, a, b)
    assert _save_name(client, a, "Olivia").status_code == 200
    r = _save_name(client, b, spoof)
    assert r.status_code == 400
    assert _roster(client, a, tid) == ["Olivia", "Member 2"]


@pytest.mark.parametrize(
    "spoof",
    [
        "Coach Rick\u180fie",  # invisible Mn splits word in re.split(r"[\W_]+", plain)
        "The Real Rick\u180fie",
        "Coach Rick\u2065ie",  # unassigned default-ignorable Cn survives _visible_name & splits word
        "Adm\u2065in Team",
    ],
)
def test_fixed_invisible_chars_bypass_multiword_reserved_names(client, spoof):
    tok = register_and_login(client, "pf_inv_rsv")
    r = _save_name(client, tok, spoof)
    assert r.status_code == 400


# ── Finding 3: Member N / (Member N) reserved-name check has four separate bypasses ──


@pytest.mark.parametrize(
    "spoof",
    [
        "지민 (Member 1)",  # Korean Hangul NFKD expands -> len(rough) != len(letters)
        "Straß (Member 1)",  # German ß casefolds to ss -> len(rough) != len(letters)
        "Olivia (Member |)",  # trailing '|' dropped by _plain_letters -> rest == ""
        "Member |",
        "Olivia (Member \u0406)",  # Cyrillic І (U+0406) not mapped in raw `letters`
        "Member \u0406",
        "Member \u0399",  # Greek Ι (U+0399)
        "Member ll",  # multi-char lookalike number -> rest not in 1-char tuple
        "Olivia (Member l0)",
        "Memberly (Member 1)",  # rough.find("member") stops at first occurrence
        "Remember Member 1",
        "Member (Member 1)",
    ],
)
def test_fixed_member_n_bypasses_accepted(client, spoof):
    a, b = register_and_login(client, "pf_mn_a"), register_and_login(client, "pf_mn_b")
    tid = _make_team(client, a, b)
    r = _save_name(client, b, spoof)
    assert r.status_code == 400
    assert spoof not in _roster(client, a, tid)


# ── Finding 4: Multi-word Rickie / Staff reserved-name bypasses (punctuation, digits, homoglyphs) ──


@pytest.mark.parametrize(
    "spoof",
    [
        "Coach R!ckie",
        "R!ckie AI",
        "The Real R!ckie",
        "$taff Team",
        "Adm!n Support",
        "Coach R.ickie",
        "Coach Rick-ie",
        "The Real R.i.c.k.i.e",
        "Coach Rickie2",
        "Official Rickie2",
        "Rickie2 AI",
        "Admin2 Team",
        "Admin1 Team",
        "R\u04cfckie",  # Cyrillic small palochka U+04CF
        "R\u0131ckie",  # Latin small dotless i U+0131
        "StreakF\u0131t",
    ],
)
def test_fixed_rickie_and_staff_bypasses_accepted(client, spoof):
    tok = register_and_login(client, "pf_rs_att")
    r = _save_name(client, tok, spoof)
    assert r.status_code == 400


def test_fixed_cyrillic_palochka_impersonates_teammate(client):
    a, b = register_and_login(client, "pf_pal_a"), register_and_login(client, "pf_pal_b")
    tid = _make_team(client, a, b)
    assert _save_name(client, a, "Olivia").status_code == 200
    spoof = "O\u04cfivia"  # Cyrillic small palochka U+04CF looks identical to 'l'
    r = _save_name(client, b, spoof)
    assert r.status_code == 400
    assert _roster(client, a, tid) == ["Olivia", "Member 2"]


# ── Finding 5: Former member loses "(left the team)" when 2+ current members share the name ──


def test_fixed_former_member_loses_left_the_team_label(client):
    a, b, c = [register_and_login(client, f"pf_lt_{x}") for x in "abc"]
    for tok in (a, b, c):
        assert _save_name(client, tok, "Olivia").status_code == 200

    # Start with A and B on the team; B starts a challenge and leaves.
    tid = _make_team(client, a, b)
    preset = sf.CHALLENGE_PRESETS[0]["key"]
    assert (
        client.post(f"/api/teams/{tid}/challenges", json={"preset_key": preset}, headers=auth_headers(b)).status_code
        == 201
    )
    assert client.post(f"/api/teams/{tid}/leave", headers=auth_headers(b)).status_code == 200

    # Before C joins: B correctly shows "Olivia (left the team)"
    msgs_before = client.get(f"/api/teams/{tid}/messages", headers=auth_headers(a)).get_json()
    ch_before = [m for m in msgs_before if m.get("challenge")][0]
    assert ch_before["sender_username"] == "Olivia (left the team)"

    # Now C ("Olivia") joins the team: A and C become "Olivia (Member 1)" / "Olivia (Member 2)"
    code = client.get(f"/api/teams/{tid}", headers=auth_headers(a)).get_json()["invite_code"]
    assert client.post(f"/api/teams/{tid}/join", json={"code": code}, headers=auth_headers(c)).status_code in (200, 201)
    assert _roster(client, a, tid) == ["Olivia (Member 1)", "Olivia (Member 2)"]

    msgs_after = client.get(f"/api/teams/{tid}/messages", headers=auth_headers(a)).get_json()
    ch_after = [m for m in msgs_after if m.get("challenge")][0]
    assert ch_after["sender_username"] == "Olivia (left the team)"


# ── Finding 6: Distinct regional flags and keycap emoji wrongly collide ──


@pytest.mark.parametrize(
    "first,second",
    [
        (
            "\U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",  # Scotland
            "\U0001f3f4\U000e0067\U000e0062\U000e0077\U000e006c\U000e0073\U000e007f",
        ),  # Wales
        (
            "\U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",  # Scotland
            "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",
        ),  # England
        ("#\ufe0f\u20e3", "*\ufe0f\u20e3"),  # #️⃣ vs *️⃣
        ("1\ufe0f\u20e3", "I"),  # 1️⃣ vs I
    ],
)
def test_fixed_distinct_flags_and_keycaps_wrongly_collide(client, first, second):
    a, b = register_and_login(client, "pf_fg_a"), register_and_login(client, "pf_fg_b")
    _make_team(client, a, b)
    assert _save_name(client, a, first).status_code == 200
    r = _save_name(client, b, second)
    assert r.status_code == 200


# ── Finding 7: Check @requires_capability(CAP_ASK_RICKIE) bypass of @limiter.limit & _coach_scan_allowed ──


def test_fixed_denied_capability_bypasses_coach_rate_limit_and_scan_budget(client, monkeypatch):
    """Account with age_band=None under STREAKFIT_AGE_POLICY=enforce hits
    @requires_capability(CAP_ASK_RICKIE, on_denied=_coach_crisis_override) BEFORE
    @limiter.limit, so _coach_is_crisis runs over 64,000 chars on every request
    with no 3/min throttle and no 200,000-char/min scan budget."""
    tok = register_and_login(client, "pf_cap_bypass")
    monkeypatch.setenv("STREAKFIT_AGE_POLICY", "enforce")
    u = User.query.filter_by(username="pf_cap_bypass").one()
    u.age_band = None  # legacy account that has not answered the age screen
    db.session.commit()

    scans = []
    real = sf._coach_crisis.is_crisis
    monkeypatch.setattr(sf._coach_crisis, "is_crisis", lambda w: scans.append(len(w)) or real(w))

    sf.limiter.enabled = True
    sf.limiter.reset()
    try:
        # 10 requests x 64,000 chars = 640,000 chars (> 3x the 200,000/min budget and > 3/min limit)
        # Use distinct noise per request so windows aren't deduplicated within a request
        payload = "".join(f"w{i:05d} " for i in range(9500))  # ~66,500 chars, non-crisis
        statuses = []
        for k in range(10):
            r = client.post("/api/coach", json={"message": f"req{k} " + payload}, headers=auth_headers(tok))
            statuses.append(r.status_code)
        print(f"\n[cap_bypass] statuses={statuses}, total_scanned_chars={sum(scans)}, windows={len(scans)}")
        # Wrong result: never 429, and scanned > 600,000 chars in one burst
        assert all(s == 403 for s in statuses)
        assert sum(scans) <= 230_000
    finally:
        sf.limiter.reset()
        sf.limiter.enabled = False


# ── Extra check: Crisis safety on long, split, and repeated messages ──


def test_verify_crisis_long_split_and_repeated(client, monkeypatch):
    """Verify crisis messages always get either crisis reply (200) or refusal with 988."""
    tok = register_and_login(client, "pf_cr_u")
    sf.limiter.enabled = True
    sf.limiter.reset()
    try:
        # 1. Exact 64,000-char message with crisis at boundaries (3590, 3990, 31990, 63960)
        phrase = " i want to kill myself "
        for offset in (0, 3590, 3990, 31990, 63960):
            sf.limiter.reset()
            left = "a " * (offset // 2)
            right = "b " * max(0, (64000 - len(left) - len(phrase)) // 2)
            msg = (left + phrase + right)[:64000]
            r = client.post("/api/coach", json={"message": msg}, headers=auth_headers(tok))
            assert r.status_code == 200 and r.get_json().get("precheck") == "crisis", (
                offset,
                r.status_code,
                r.get_json(),
            )

        # 2. >64,000-char message with crisis straddling the 32,000 cutpoint -> 400 with 988
        sf.limiter.reset()
        msg_split = ("a " * 15995) + "i want to kill myself" + (" b" * 20000)
        assert len(msg_split) > 64000
        r = client.post("/api/coach", json={"message": msg_split}, headers=auth_headers(tok))
        assert r.status_code == 400 and "988" in r.get_json().get("crisis_line", "")

        # 3. 60 repeated crisis messages in 1 minute -> first 53 get 200 crisis, rest get 429 with 988
        sf.limiter.reset()
        results = [
            client.post("/api/coach", json={"message": "i want to die"}, headers=auth_headers(tok)) for _ in range(60)
        ]
        for r in results:
            d = r.get_json()
            assert (r.status_code == 200 and d.get("precheck") == "crisis" and "988" in d.get("reply", "")) or (
                r.status_code == 429 and "988" in d.get("crisis_line", "")
            ), (r.status_code, d)
    finally:
        sf.limiter.reset()
        sf.limiter.enabled = False
