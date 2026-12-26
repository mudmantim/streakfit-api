"""What StreakFit says about keeping data matches what it does (proposal Gaps 3-5).

* The data export said `"everything_else": "kept while the account exists"`,
  which was false for team messages: they have no time limit and outlive the
  account (Gap 3; the window itself is an OWNER DECISION, so the export now
  says there is none rather than promising one).
* Team history -- moments, challenges, "a photo was shared" -- outlives a
  deleted account without the person's name, and nothing said so (Gap 5a).
* There was no privacy page at all (Gap 4). Its day counts come from the
  constants the code enforces. Owner decision of 2026-12-18 ("write it"),
  replacing #5 of 2026-11-14: it is finished and PUBLISHED by default, linked
  from sign-up and Settings; STREAKFIT_PRIVACY_PAGE_PUBLISHED=0 turns it off.
* Owner decisions #2-#4 (2026-11-14): messages and history have no time limit,
  said plainly; photos are "scheduled for erasure", kept only by a legal hold.
"""
import pathlib
import re

import pytest

import app as A
from conftest import auth_headers, register_and_login

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _export(client, name='disc_user'):
    tok = register_and_login(client, name)
    r = client.get('/api/me/data', headers=auth_headers(tok))
    assert r.status_code == 200
    return r.get_json()['retention']


# ── The export ─────────────────────────────────────────────────────────────

def test_the_export_no_longer_says_messages_are_kept_only_while_the_account_exists(client):
    ret = _export(client)
    assert 'team_messages' in ret
    assert 'no time limit' in ret['team_messages']
    assert 'after you delete your account' in ret['team_messages']
    assert 'without your name' in ret['team_messages']
    # The catch-all no longer covers shared team content by omission.
    assert ret['everything_else'] != 'kept while the account exists'


def test_the_export_says_messages_have_no_time_limit_explicitly(client):
    """Owner decision #2 (2026-11-14): kept, and said plainly. Wording only."""
    assert _export(client, 'disc_msgs')['team_messages'] == (
        "kept in the team with no time limit: they are not deleted after any "
        "set time. They stay after you delete your account, without your name, "
        "and are deleted if the team itself is deleted")


def test_the_export_says_history_left_by_a_deleted_account_is_kept(client):
    """Owner decision #3 (2026-11-14): orphaned moments are disclosed, not
    deleted. Wording only."""
    assert _export(client, 'disc_hist')['team_history'] == (
        "team history (who joined or left, challenges, that a photo was shared) "
        "is kept in the team with no time limit: it is not deleted after any set "
        "time. If you delete your account it stays, without your name")


def test_the_export_discloses_team_history_and_photo_expiry(client):
    ret = _export(client, 'disc_user2')
    assert 'stays' in ret['team_history'] and 'without your name' in ret['team_history']
    assert ret['team_photo_days'] == A.PHOTO_RETENTION_DAYS
    assert f'{A.PHOTO_RETENTION_DAYS} days' in ret['team_photos']
    assert 'deleted with your account' in ret['teams_you_created']


def test_the_export_does_not_promise_photo_erasure_unconditionally(client):
    """Owner decision #4 (2026-11-14): no "erased at 30 days" while the
    production sweeper is unverified; legal holds keep a photo, a pending
    report does not."""
    photos = _export(client, 'disc_photo')['team_photos']
    assert photos == (
        f"a photo you share with a team is shown for {A.PHOTO_RETENTION_DAYS} "
        "days. After that, its picture and caption are scheduled for erasure. A "
        "legal hold on the photo, its message, the person who sent it or the "
        "team keeps it until the hold is lifted. A report that is still being "
        "reviewed does not keep it. You can delete it sooner.")
    assert 'are erased' not in photos and 'then its picture' not in photos


# ── The delete-account screen ──────────────────────────────────────────────

def test_the_delete_screen_discloses_what_stays_and_what_happens_to_teams():
    js = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
    body = js[js.index('function openDeleteAccount()'):js.index('// ── StreakFit photo filters')]
    assert 'team history' in body and 'without your name' in body
    assert "'them, with no time limit.'" in body
    assert 'A team only you are in is deleted too' in body
    # Round 6 (owner decision #1): every handover is refused until an age can
    # be confirmed, so the screen points at Leave Team (which offers "nobody"),
    # and (D-R5-1) does not promise immediate deletion of a kept team.
    assert 'Leave Team first' in body and 'leave it without an owner' in body
    assert "it's kept only until that ends" in body
    assert 'Hand over the team' not in body


# ── The privacy page: unpublished by default until Tim resolves the TIM
#    CHECK items (tester round 1, B2, 2026-12-18) ─────────────────────────────

@pytest.fixture()
def published(app):
    """STREAKFIT_PRIVACY_PAGE_PUBLISHED=1, with the owner check skipped so
    the draft's text can be read (tester round 2, NS4: for real, the page is
    not served while a TIM CHECK is left; tests/test_tester_round2_fixes.py)."""
    before = app.config['PRIVACY_PAGE_PUBLISHED']
    app.config['PRIVACY_PAGE_PUBLISHED'] = True
    app.config['PRIVACY_PAGE_SKIP_OWNER_CHECK'] = True
    try:
        yield
    finally:
        app.config['PRIVACY_PAGE_PUBLISHED'] = before
        app.config.pop('PRIVACY_PAGE_SKIP_OWNER_CHECK', None)


@pytest.fixture()
def unpublished(app):
    """The default (STREAKFIT_PRIVACY_PAGE_PUBLISHED unset)."""
    before = app.config['PRIVACY_PAGE_PUBLISHED']
    app.config['PRIVACY_PAGE_PUBLISHED'] = False
    try:
        yield
    finally:
        app.config['PRIVACY_PAGE_PUBLISHED'] = before


def test_the_privacy_page_is_unpublished_unless_the_environment_says_exactly_1():
    assert A.app.config['PRIVACY_PAGE_PUBLISHED'] is False
    src = (ROOT / 'app.py').read_text(encoding='utf-8')
    assert ("app.config['PRIVACY_PAGE_PUBLISHED'] = (\n"
            "    os.environ.get('STREAKFIT_PRIVACY_PAGE_PUBLISHED', '').strip() == '1')") in src


UNPUBLISHED_PATHS = ['/privacy', '/privacy/', '/privacy?x=1', '/privacy.html',
                     '/Privacy', '/PRIVACY', '/pages/privacy.html', '/privacy/index.html',
                     '/static/privacy.html', '/static/../pages/privacy.html',
                     '/static/%2e%2e/pages/privacy.html', '/pages/', '/sitemap.xml',
                     '/robots.txt', '/static/pages/privacy.html']


@pytest.mark.parametrize('path', UNPUBLISHED_PATHS)
def test_no_url_serves_the_page_while_it_is_switched_off(client, unpublished, path):
    unknown = client.get('/no-such-page-at-all')
    for method in ('GET', 'HEAD'):
        r = client.open(path, method=method)
        assert r.status_code == 404, (method, path, r.status_code)
        if method == 'GET':
            body = r.get_data(as_text=True)
            assert 'How StreakFit handles your data' not in body
            # Indistinguishable from any unknown path.
            assert r.get_json() == unknown.get_json()


def test_no_page_links_to_the_privacy_page_while_it_is_switched_off(client, unpublished):
    A._ASSET_VERSION_CACHE.pop('__rendered_index__:privacy=0', None)
    for path in ('/', '/static/index.html', '/admin', '/static/app.js',
                 '/static/admin.html', '/manifest.json', '/static/manifest.json',
                 '/sw.js'):
        r = client.get(path)
        if r.status_code != 200:
            continue
        body = r.get_data(as_text=True)
        assert 'href="/privacy"' not in body, path
        assert 'auth-privacy-link' not in body and 'id="link-privacy"' not in body, path
    root = client.get('/').get_data(as_text=True)
    assert 'id="settings-row-privacy"' not in root
    assert '<!--privacy-link:' not in root      # the markers are removed, not shown


def test_the_page_is_no_longer_a_draft():
    html = (ROOT / 'pages' / 'privacy.html').read_text(encoding='utf-8')
    assert 'privacy-draft-banner' not in html and 'DRAFT' not in html
    assert 'Owner to confirm' not in html and 'class="todo"' not in html


def test_the_privacy_page_is_served_signed_out(client, published):
    r = client.get('/privacy')
    assert r.status_code == 200
    assert r.headers['Content-Type'].startswith('text/html')
    html = r.get_data(as_text=True)
    assert '<title>StreakFit privacy policy</title>' in html
    # Every placeholder was filled; nothing like $photo_days leaks through.
    assert not re.search(r'\$[a-z_]+', html)


def test_the_privacy_page_day_counts_match_the_constants(client, published):
    html = client.get('/privacy').get_data(as_text=True)
    assert f'<span id="privacy-photo-days">{A.PHOTO_RETENTION_DAYS}</span>' in html
    assert f'<span id="privacy-coach-days">{A._COACH_TURN_MAX_AGE_DAYS}</span>' in html
    assert f'{A.EVIDENCE_RETENTION_DAYS_AFTER_CLOSURE} days after the report is closed' in html
    assert f'{A.PHOTO_EVIDENCE_MAX_AGE_DAYS} days after capture' in html


def test_the_privacy_page_discloses_what_outlives_an_account(client, published):
    html = client.get('/privacy').get_data(as_text=True)
    assert 'without your name' in html
    assert ('Team messages:</strong> kept in the team with no time limit. They are '
            'not deleted after any set time. They are deleted if the team itself is '
            'deleted.') in html
    assert ('<strong>Team history</strong> (who joined or left, challenges, "a photo '
            'was shared"): kept in the team with no time limit. It is not deleted '
            'after any set time.') in html
    assert '<li>messages you posted, with no time limit;</li>' in html
    assert 'A team that only you are in is deleted with your account' in html


def test_the_privacy_page_photo_wording_is_conditional(client, published):
    html = client.get('/privacy').get_data(as_text=True)
    assert ('After that, the picture and its caption are scheduled for erasure. A '
            'legal hold on the photo, its message, the person who sent it or the team '
            'keeps the photo until the hold is lifted. A report that is still being '
            'reviewed does not keep it.') in html
    assert 'After that the picture and its caption are erased' not in html


def test_the_privacy_page_invents_no_legal_facts(client, published):
    """Facts the code cannot supply were TIM CHECK comments until the owner settled them;
    and the page claims no law it complies with."""
    html = client.get('/privacy').get_data(as_text=True)
    src = (ROOT / 'pages' / 'privacy.html').read_text(encoding='utf-8')
    # All settled by the owner, 2026-12-26.
    assert 'TIM CHECK' not in src
    for fact in ('<strong>Render</strong>', '<strong>Neon</strong>', 'for up to 6 hours', 'for 7 days'):
        assert fact in html
    assert 'COPPA' not in html and 'GDPR' not in html and 'complian' not in html.lower()


def test_the_privacy_page_names_the_operator_and_contact_only(client, published):
    html = client.get('/privacy').get_data(as_text=True)
    assert "Tim Hill / Mudman's Mad Lab" in html
    assert 'mailto:webmaster@mudmantimsapps.com' in html
    assert 'Michigan' not in html
    # No street address: no ZIP-like number or street words.
    assert not re.search(r'\b\d{5}(?:-\d{4})?\b', html)
    for word in (' Street', ' St.', ' Avenue', ' Ave', ' Road', ' Suite', 'P.O. Box'):
        assert word not in html


def test_the_privacy_page_discloses_anthropic_and_the_age_rules(client, published):
    html = client.get('/privacy').get_data(as_text=True)
    assert 'Anthropic' in html and 'Ask Rickie is for people 13 and over' in html
    assert 'Teens can also use Ask Rickie' in html
    assert 'Kids mode' in html and 'no account' in html
    assert 'never the month or year' in html
    assert f'after {A._child_lock_retention_days()} days' in html
    assert 'not stored and not sent to Anthropic' in html


def test_the_age_rules_on_the_page_match_the_code():
    """What the page says each band may do is what can() allows."""
    assert A.CAP_ASK_RICKIE in A._teen_capabilities()      # 2026-12-18
    assert {'teams', 'team_chat', 'team_photos'} <= set(A._teen_capabilities())


def test_once_published_the_page_is_linked_from_sign_up_and_settings(client, published):
    A._ASSET_VERSION_CACHE.pop('__rendered_index__:privacy=1', None)
    index = client.get('/').get_data(as_text=True)
    assert 'id="auth-privacy-link" href="/privacy"' in index
    assert 'id="link-privacy"' in index and 'href="/privacy"' in index
    assert '<!--privacy-link:' not in index


def test_the_service_worker_never_serves_a_cached_policy():
    sw = (ROOT / 'static' / 'sw.js').read_text(encoding='utf-8')
    assert "url.pathname === '/privacy'" in sw
    assert "const CACHE = 'streakfit-v1021';" in sw


# ── PR #23 round 8: no promise of a handover nobody can receive ────────────
# Owner decision #1 (P1): a team can only be handed to a member who is an
# adult and not suspended. Owner decision 9 (2026-11-17): an adult answer to
# the age question counts. Without such a member a team with members is left
# ownerless and read-only (P3, P4-safety (b)); P9 keeps a reported solo team
# ownerless. Copy finalised from the child-safety packet's section 9 draft.

_TEAMS_YOU_CREATED = (
    "a team only you are in is deleted with your account or when you leave it; "
    "if any of it has to be kept for a safety review or a legal hold, it is kept "
    "only until that ends and then deleted. A team with other people in it can "
    "only be handed to a member who has told StreakFit they are an adult and "
    "whose account has no restrictions. When you leave such a team you hand it "
    "to one of them or leave it without an owner, which you need to do before "
    "you can delete your account; a team you created and have already left is "
    "handed to the longest-standing such member when you delete your account, "
    "or left without an owner if there is none. A team with no owner is "
    "read-only: its members can still read it, report a problem, delete photos "
    "they shared, leave it and delete their accounts, and it may stay like that "
    "with no end date")

_STALE_PROMISES = ('handed to the member you choose', 'Hand over the team, or Leave Team',
                   'choose who looks after it (', 'They get Remove and Rotate Code. You stay')


def test_round8_the_export_does_not_promise_a_handover(client):
    text = _export(client, 'r8_export')['teams_you_created']
    assert text == _TEAMS_YOU_CREATED
    for stale in _STALE_PROMISES:
        assert stale not in text
    # Neutral: names no report about anyone (same words as the delete sheet).
    for word in ('reported', 'investigat', 'suspend', 'moderat'):
        assert word not in text


def test_round8_the_export_handover_rule_matches_the_server_refusal():
    """The export and the refusal shown on a handover say the same rule."""
    rule = ("can only be handed to a member who has told StreakFit they are an "
            "adult and whose account has no restrictions")
    assert rule in A._NEW_OWNER_NOT_ELIGIBLE_MESSAGE
    assert rule in A.TEAMS_YOU_CREATED_EXPORT_TEXT


def test_round8_the_privacy_draft_describes_ownerless_teams(client, published):
    html = client.get('/privacy').get_data(as_text=True)
    assert (
        "<p><strong>Teams you created.</strong> A team that only you are in is deleted "
        "with your account, along with its chat, photos and history. If any of it has "
        "to be kept for a safety review or a legal hold, it is kept only until that "
        "ends and then deleted. If other people are still in it, open the team and "
        "use Leave Team before you delete your account. A team can only be handed to "
        "a member who has told StreakFit they are an adult and whose account has no "
        "restrictions; Leave Team lets you choose one of them, or leave the team "
        "without an owner. A team you created and have already left is handed to the "
        "longest-standing such member when you delete your account, or left without "
        "an owner if there is none. A team with no owner is "
        "read-only: nobody can post in it or join it, and its members can still read "
        "it, report a problem, delete photos they shared, leave it and delete their "
        "accounts. StreakFit can't give it a new owner yet, so it may stay like that "
        "with no end date.</p>") in html
    assert (
        "<p>Deletion has to wait while a safety report that you made, or that is "
        "about you or something you posted, is still being reviewed or is under a "
        "legal hold. A report about a team you created does not make your deletion "
        "wait; what happens to that team is described above.</p>") in html
    assert 'a safety report that involves you is still being reviewed' not in html
    for stale in _STALE_PROMISES:
        assert stale not in html


def test_round1_the_privacy_page_is_unpublished_by_default(client):
    """B2: the page is served only when the environment switch says so."""
    assert A.app.config['PRIVACY_PAGE_PUBLISHED'] is False
    assert client.get('/privacy').status_code == 404
    html = client.get('/').get_data(as_text=True)
    assert 'href="/privacy"' not in html


def test_round1_the_served_page_has_no_html_comments(client, published, tmp_path, monkeypatch):
    """B2: notes stay in the source for Tim, never in the page."""
    src = (ROOT / 'pages' / 'privacy.html').read_text(encoding='utf-8')
    page = tmp_path / 'privacy.html'
    page.write_text(src.replace('</main>', '<!-- TIM CHECK: a note -->\n</main>'), encoding='utf-8')
    assert 'TIM CHECK' in page.read_text(encoding='utf-8')
    monkeypatch.setattr(A, '_PRIVACY_PAGE', str(page))
    body = client.get('/privacy').get_data(as_text=True)
    assert '<!--' not in body and '-->' not in body
    assert 'TIM CHECK' not in body
    assert '<h1' in body                 # the policy itself is still there


def test_round1_render_yaml_turns_the_locked_account_sweep_on(monkeypatch):
    """B2: the page promises locked under-13 accounts are deleted after N
    days; the sweeper does that only with STREAKFIT_CHILD_LOCK_SWEEP=on, on
    the web service whose start command runs the sweeper."""
    text = (ROOT / 'render.yaml').read_text(encoding='utf-8')
    web = text[text.index('  - type: web'):text.index('  - type: cron')]
    assert 'STREAKFIT_RETENTION_SWEEPER=1 gunicorn' in web
    assert ('      - key: STREAKFIT_CHILD_LOCK_SWEEP\n'
            '        value: "on"\n') in web
    monkeypatch.setenv('STREAKFIT_CHILD_LOCK_SWEEP', 'on')
    assert A._child_lock_sweep_mode() == A.CHILD_LOCK_SWEEP_ON


def test_round8_the_hand_over_help_text_states_the_rule():
    js = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
    assert ("var HANDOVER_HELP_TEXT = 'A team can only be handed to a member who has "
            "told StreakFit ' +\n    'they are an adult and whose account has no "
            "restrictions. The new owner gets ' +\n    'Remove and Rotate Code, and you "
            "stay in the team.';") in js
    # Stale since the age question records an adult band (packet section 9).
    assert "confirm anyone" not in js
    body = js[js.index('function _buildHandOverSection(data)'):]
    body = body[:body.index('\nfunction ')]
    assert 'status.textContent = HANDOVER_HELP_TEXT;' in body
    assert 'They get Remove and Rotate Code. You stay in the team.' not in js
