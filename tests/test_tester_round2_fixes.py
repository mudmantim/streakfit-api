"""Tester round 2 (2026-12-18): NS2, NS4, NS6, NS7, NS8 and the nits.

Report: ~/mad-lab/streakfit-tester-round2-2026-12-18/REPORT.md. NB1, NB2
and NS5 are in tests/test_tester_round2_crisis.py. The Anthropic client is
always faked: no test calls the real API.
"""
import pathlib

import pytest

import app as appmod

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRIVACY_SRC = (ROOT / 'pages' / 'privacy.html').read_text(encoding='utf-8')


# ── NS4: publishing is refused while the owner's items are open ─────────────

@pytest.fixture()
def switch_on(app):
    app.config['PRIVACY_PAGE_PUBLISHED'] = True
    appmod._privacy_source_cache.clear()
    try:
        yield
    finally:
        app.config['PRIVACY_PAGE_PUBLISHED'] = False
        appmod._privacy_source_cache.clear()


def test_ns4_the_source_still_has_open_items():
    assert 'TIM CHECK' in PRIVACY_SRC
    assert '[EFFECTIVE DATE]' in PRIVACY_SRC


def test_ns4_the_switch_does_not_publish_an_unfinished_page(client, switch_on):
    assert appmod._privacy_page_unresolved()
    assert client.get('/privacy').status_code == 404
    assert 'href="/privacy"' not in client.get('/').get_data(as_text=True)


def test_ns4_the_refusal_is_logged(client, switch_on, caplog):
    with caplog.at_level('ERROR'):
        client.get('/privacy')
    assert 'event=privacy_page_refused' in caplog.text
    assert 'TIM CHECK' in caplog.text and 'effective date' in caplog.text


def test_ns4_a_finished_page_is_served(client, switch_on, tmp_path, monkeypatch):
    done = PRIVACY_SRC.replace('[EFFECTIVE DATE]', '1 February 2027')
    import re
    done = re.sub(r'<!-- TIM CHECK:.*?-->', '', done, flags=re.S)
    page = tmp_path / 'privacy.html'
    page.write_text(done, encoding='utf-8')
    monkeypatch.setattr(appmod, '_PRIVACY_PAGE', str(page))
    assert appmod._privacy_page_unresolved() == []
    r = client.get('/privacy')
    assert r.status_code == 200 and '1 February 2027' in r.get_data(as_text=True)


@pytest.mark.parametrize('leftover', ['<!-- TIM CHECK: one left -->', 'Effective date: [EFFECTIVE DATE].'])
def test_ns4_any_one_leftover_blocks_it(client, switch_on, tmp_path, monkeypatch, leftover):
    import re
    done = re.sub(r'<!-- TIM CHECK:.*?-->', '', PRIVACY_SRC.replace('[EFFECTIVE DATE]', '1 Feb 2027'),
                  flags=re.S)
    page = tmp_path / 'privacy.html'
    page.write_text(done.replace('</main>', leftover + '</main>'), encoding='utf-8')
    monkeypatch.setattr(appmod, '_PRIVACY_PAGE', str(page))
    assert client.get('/privacy').status_code == 404


def test_ns4_the_sweep_tim_check_is_no_longer_stale():
    assert 'it is OFF by default' not in PRIVACY_SRC
    assert 'render.yaml now sets it "on"' in PRIVACY_SRC


# ── NS6: crisis protocol section 8 ──────────────────────────────────────────

def test_ns6_section_8_says_teens_have_rickie_and_the_model_is_unevaluated():
    doc = (ROOT / 'docs' / 'safety' / 'crisis-response-protocol.md').read_text(encoding='utf-8')
    sec8 = doc[doc.index('## 8.'):doc.index('## 9.')].replace('\n  ', ' ')
    assert 'Ask Rickie is for adults only' not in sec8
    assert 'teens (13-17) have Ask Rickie' in sec8
    assert 'the real model is unevaluated' in sec8


# ── NS7: no username is ever sent as a name ─────────────────────────────────

def test_ns7_a_username_never_reaches_rickies_context(app):
    from app import User, db
    for name in ('tess_teen', 'tom_teen', 'Sam'):
        u = User(username=name, password_hash='x')
        db.session.add(u)
        db.session.commit()
        block = appmod._build_rickie_context(u)
        assert name not in block and 'do not know their name' in block


def test_ns7_the_shared_wording_matches():
    assert 'never your username' in appmod.ANTHROPIC_SHARED_TEXT
    assert 'reads like a name' not in appmod.ANTHROPIC_SHARED_TEXT
