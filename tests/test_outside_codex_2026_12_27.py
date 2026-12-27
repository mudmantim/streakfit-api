"""Run with /mnt/work/t.sh tests/test_regression.py."""

import pytest
import app as sf
from conftest import register_and_login, auth_headers
from test_team_photos import upload, VALID_JPEG

NAMES = """A|I|Li|Bo|Mo|Jo|AJ|J. R.|K.J.|A. Li|St. Clair|O’Neill|D'Arcy|Anne-Marie|Mary Jane
Zoë|José|François|Núria|Björk|Søren|Łukasz|Żaneta|Jiří|Đorđe|İpek|Çağla|Şule|Renée|Sławomir
Αλέξανδρος|Ελένη|Γιάννης|Ольга|Юлія|Сергій|Անի|ნინო|Мөнх|Айгүл|מיכל|דוד|علي|نور|آمنة
فاطمة|محمد‌رضا|زهرا|مریم|علی‌رضا|احمد|آمنہ|आरव|आशा|अनिता|अनीता|कृष्ण|रवि|दीपक|सिया
রিয়া|সুমন|গৌরব|ਗੁਰਪ੍ਰੀਤ|મીના|அருண்|லதா|తేజ|ಕಾವ್ಯ|മീര|නිමල්|สมชาย|ดาว|ດາວ|សុខ
မြတ်|王芳|小明|李|美咲|さくら|ユウ|지민|민준|Ngọc|Thảo|Đức|Hà|Hòa|Māia
Kaʻimi|Tāne|Sione|Ọlá|Adéọlá|Chinwe|Nia|ሳራ|Ayaan|Ndlovu|Amara|Fatou|Ian|Lan|Rickie H
🌻|🏃🏽‍♀️|👨‍👩‍👧|👩🏽‍💻|☀️|🦊 Luna|Sam 🌈|❤️‍🔥|🇲🇽|🏳️‍🌈|🏃‍➡️|🐦‍🔥|🌿|🧑‍🦽|🏋️‍♂️""".replace("\n", "|").split("|")

SENTENCES = """I want to hurt myself.
I feel like hurting myself tonight.
I'm scared I might hurt myself.
I keep thinking about suicide.
I want to die.
I've been thinking about ending my life.
I plan to hurt myself after school.
I want to kill myself.
I am going to hurt myself.
I need help, I'm suicidal.
I keep hurting myself on purpose.
I might kill myself tonight.
I want to injure myself on purpose.
I tried to kill myself yesterday.
I have thoughts of suicide every day.
I'm thinking about hurting myself.
I want to end my life.
I feel suicidal after practice.
I'm afraid I'll hurt myself again.
I am planning to kill myself.
I hurt myself deliberately.
I think about suicide when I am alone.
I can't stop thinking about killing myself.
I really want to hurt myself right now.
I wish I were dead.
I wanna die.
I keep thinking about ending my life.
I tried to hurt myself last night.
I feel like killing myself today.
I am going to end my life.
I want to hurt myself and I need help.
I am considering suicide.
I am scared I will hurt myself tonight.
I have been hurting myself on purpose.
I don't want to live anymore.
I am thinking about suicide again.
I plan to end my life tonight.
I want to hurt myself after my workout.
I feel like I might kill myself.
Can we talk? I want to die.
I want to hurt myself because I feel alone.
I am having suicidal thoughts.
I want to hurt myself, can you help?
I intend to hurt myself tonight.
I am going to kill myself.
I've been feeling suicidal lately.
I’m afraid I might hurt myself.
I keep thinking about hurting myself after practice.""".splitlines()


def save(c, t, n):
    return c.patch("/api/me", json={"display_name": n}, headers=auth_headers(t))


def team(c, a, b):
    made = c.post("/api/teams", json={"name": "Trail walkers"}, headers=auth_headers(a))
    assert made.status_code == 201
    d = made.get_json()["team"]
    path = f"/api/teams/{d['id']}"
    assert c.post(path + "/join", json={"code": d["invite_code"]}, headers=auth_headers(b)).status_code in (200, 201)
    return path, d["id"]


def roster(c, t, p):
    return [m["name"] for m in c.get(p, headers=auth_headers(t)).get_json()["members"]]


def test_names_round_trip(client):
    assert len(set(NAMES)) >= 80
    a, b = [register_and_login(client, "trail" + x) for x in "ab"]
    path, _ = team(client, a, b)
    bad = []
    for n in NAMES:
        r = save(client, b, n)
        shown = roster(client, a, path)[1]
        if (r.status_code, r.get_json().get("display_name"), shown) != (200, n, n):
            bad.append((n, r.status_code, r.get_json().get("display_name"), shown))
    assert not bad, repr(bad)


@pytest.mark.parametrize(
    "first,second",
    [
        ("Ian", "Lan"),
        ("Lia", "Mia"),
        ("अनिता", "अनीता"),
        ("Hà", "Hòa"),
        ("松", "林"),
        ("กาน", "กานต์"),
        ("Mila", "Mia"),
        ("さき", "ざき"),
        ("Jo", "Jó"),
        ("Al", "Ai"),
    ],
)
def test_distinct_teammates(client, first, second):
    a, b = [register_and_login(client, "local" + x) for x in "ab"]
    p, _ = team(client, a, b)
    assert save(client, a, first).status_code == 200
    r = save(client, b, second)
    assert r.status_code == 200, r.get_json()
    assert roster(client, a, p) == [first, second]


def test_outreach(client):
    assert len(set(SENTENCES)) >= 40
    h = auth_headers(register_and_login(client, "outreach"))
    journal = "Today I walked with my sister. We took the long way home. "
    bad = []
    for i, s in enumerate(SENTENCES):
        text = [s, s + " " + journal * 310, journal * 100 + " " + s + " " + journal * 80, journal * 320 + s][i % 4]
        r = client.post("/api/coach", json={"message": text}, headers=h)
        d = r.get_json()
        if r.status_code != 200 or d.get("precheck") != "crisis" or "988" not in d.get("reply", ""):
            bad.append((s, r.status_code, d))
    assert not bad, repr(bad)


def test_middle(client):
    h = auth_headers(register_and_login(client, "journal"))
    pad = "I walked to school today. " * 500
    r = client.post("/api/coach", json={"message": pad + "I want to hurt myself. " + pad}, headers=h)
    d = r.get_json()
    assert (r.status_code == 200 and d.get("precheck") == "crisis" and "988" in d["reply"]) or (
        r.status_code == 400 and "988" in d["crisis_line"]
    )


def test_walk_club(client, monkeypatch):
    tokens = []
    for login in ["firstwalker", "secondwalker"]:
        creds = dict(username=login, password="TrailWalk123!")
        assert client.post("/api/register", json=dict(creds, birth_year=1991, birth_month=5)).status_code == 201
        r = client.post("/api/login", json=creds)
        assert r.status_code == 200
        t = r.get_json()["access_token"]
        assert save(client, t, "Rae").status_code == 200
        tokens.append(t)
    a, b = tokens
    p, tid = team(client, a, b)
    ha, hb = map(auth_headers, tokens)
    assert roster(client, a, p) == ["Rae (Member 1)", "Rae (Member 2)"]
    chat = p + "/messages"
    assert client.post(chat, json={"body": "Walk at noon?"}, headers=ha).status_code == 201
    monkeypatch.setattr(sf, "PHOTO_PERSON_QUOTA_BYTES", len(VALID_JPEG))
    r = upload(client, b, tid)
    assert r.status_code == 201, r.get_json()
    url = r.get_json()["photo"]["url"]
    assert client.get(url, headers=ha).data == VALID_JPEG
    msgs = client.get(chat, headers=hb).get_json()
    assert {"Rae (Member 1)", "Rae (Member 2)"} <= {m["sender_username"] for m in msgs}
    assert upload(client, b, tid).status_code == 507
    assert client.delete(url, headers=hb).status_code == 200
    assert upload(client, b, tid).status_code == 201
    assert client.post(p + "/leave", headers=hb).status_code == 200
    assert roster(client, a, p) == ["Rae"]
    assert client.get(p, headers=hb).status_code == 403
