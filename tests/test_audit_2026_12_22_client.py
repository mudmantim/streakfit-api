"""Independent audit, 2026-12-22: the browser findings, run for real.

static/app.js and static/kids.js are executed under node against a small
stand-in for the page (tests/fake_browser.js). Skipped where node is missing.
Every test here failed on e012449 unless its docstring says otherwise.
"""
import pathlib
import shutil
import subprocess

import pytest

TESTS = pathlib.Path(__file__).resolve().parent

pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')

PRELUDE = """
const { app, document, calls, waiting, settle, main, windowEvents, setNow, load, button, assert } = require(%r);
(async () => {
%%s
})().then(() => process.exit(0), e => { console.error(e && e.stack || e); process.exit(1); });
""" % str(TESTS / 'fake_browser.js')

SIGNED_IN = """
load('app.js');
const signIn = (id) => { app.localStorage.setItem('streakfit_token', 'tok' + id);
                         app.currentUser = { id, username: 'user' + id, coach_break: null, rickie_mode: 'full' }; };
signIn(1);
"""


def run(js, prelude=SIGNED_IN):
    out = subprocess.run(['node', '-e', PRELUDE % (prelude + js)],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-3000:]


# --- app_part04 #1 and #2: the next person sees the last person's things ------

BOOK = """
const page = () => document.getElementById('mb-page-content').textContent;
app.MEMORY_BOOK_BUILDERS = Object.fromEntries(Object.keys(app.MEMORY_BOOK_BUILDERS).map(k =>
    [k, d => { const e = document.createElement('p'); e.textContent = d.secret; return e; }]));
"""


def test_the_next_account_never_sees_the_previous_memory_book():
    run(BOOK + """
    app.openMemoryBook(); await settle();
    await waiting('/api/memory-book').reply(200, { secret: 'A private' });
    assert.ok(page().includes('A private'));
    app.closeMemoryBook();
    app.handleLogout(); signIn(2);
    app.openMemoryBook(); await settle();
    await document.getElementById('mb-next').click();          // before B's book arrives
    assert.ok(!page().includes('A private'), page());
    await waiting('/api/memory-book').reply(500, {});           // and after it fails
    await document.getElementById('mb-next').click();
    assert.ok(!page().includes('A private'), page());
    """)


def test_a_reply_meant_for_the_previous_account_is_dropped():
    run(BOOK + """
    app.openMemoryBook(); await settle();
    const late = waiting('/api/memory-book');
    app.handleLogout(); signIn(2);
    app.openMemoryBook(); await settle();
    await late.reply(200, { secret: 'A private' });
    assert.ok(!page().includes('A private'), page());
    await waiting('/api/memory-book').reply(200, { secret: 'B own' });
    assert.ok(page().includes('B own'));
    """)


def test_a_late_401_for_the_previous_account_does_not_sign_out_the_next():
    run("""
    app.api('/api/slow'); const late = waiting('/api/slow');
    app.handleLogout(); signIn(2);
    await late.reply(401, {});
    assert.equal(app.localStorage.getItem('streakfit_token'), 'tok2');
    """)


def test_an_expired_session_closes_the_memory_book():
    run(BOOK + """
    app.openMemoryBook(); await settle();
    await waiting('/api/memory-book').reply(401, {});
    assert.ok(!document.querySelectorAll('.mb-overlay').some(o => o.classList.contains('open')));
    assert.notEqual(document.body.style.overflow, 'hidden');
    """)


def test_the_next_account_never_sees_the_previous_rickie_chat():
    """Not in the audit; found checking it. Same leak, more private: the chat
    stayed on the page AND went to the server as the next account's history."""
    run("""
    app._askRickieAllowed = () => true; app._rickieOff = () => false;
    app.openCoach({ type: 'general' });
    app._sendCoachMessage('my knee hurts', { type: 'general' }); await settle();
    await waiting('/api/coach').reply(200, { reply: 'rest it' });
    assert.ok(main.textContent.includes('my knee hurts'));
    app.handleLogout(); signIn(2);
    assert.ok(!document.body.textContent.includes('my knee hurts'), 'still on the page');
    app.openCoach({ type: 'general' });
    assert.ok(!document.body.textContent.includes('my knee hurts'), 'back when reopened');
    app._sendCoachMessage('hello', { type: 'general' }); await settle();
    assert.deepEqual(waiting('/api/coach').body.history, []);
    """)


def test_a_rickie_reply_that_arrives_after_logout_goes_nowhere():
    run("""
    app._askRickieAllowed = () => true; app._rickieOff = () => false;
    app.openCoach({ type: 'general' });
    app._sendCoachMessage('private question', { type: 'general' }); await settle();
    const late = waiting('/api/coach');
    app.handleLogout(); signIn(2);
    app.openCoach({ type: 'general' });
    await late.reply(200, { reply: 'private answer' });
    assert.ok(!document.body.textContent.includes('private'));
    assert.equal(app._coachHistory.length, 0);
    """)


def test_an_open_team_panel_does_not_stay_over_the_login_screen():
    run("""
    app.openTeamPanel({ id: 7, name: 'Family', member_count: 2, campfire_stage: 'x', total_team_missions: 1 });
    app._appendTeamMsg({ sender_type: 'user', sender_user_id: 5, sender_username: 'Jo', body: 'family secret',
                         created_at: '2026-12-01T00:00:00' });
    assert.ok(document.body.textContent.includes('family secret'));
    app.handleLogout();
    assert.ok(!document.body.textContent.includes('family secret'));
    assert.ok(!document.querySelectorAll('.team-panel-overlay').some(o => o.classList.contains('open')));
    """)


# --- app_part02 #1: the retry that left a team with no owner ------------------

LEAVE = """
const row = app._buildLeaveTeamRow({ id: 7, name: 'Family', is_creator: true,
    members: [{ user_id: 1 }, { user_id: 2, name: 'Jo' }] });
document.body.appendChild(row);
const btn = button(row, 'Leave Team'), select = row.walk().find(e => e.tagName === 'SELECT');
const pick = async v => { select.value = v; await select.fire('change'); };
"""


def test_a_failed_leave_forgets_the_nobody_choice():
    run(LEAVE + """
    await btn.click(); await pick('none');
    btn.click(); await settle();
    assert.deepEqual(waiting('/leave').body, { no_owner: true });
    await waiting('/leave').fail();
    await btn.click();                                    // starts again
    assert.ok(btn.textContent.includes('hand over'));
    btn.click(); await settle();                          // and asks again
    assert.ok(!calls.some(c => !c.done && c.url.endsWith('/leave')), 'left without an owner');
    assert.ok(row.textContent.includes('Choose who looks after the team'));
    """)


def test_choosing_nobody_again_still_works():
    run(LEAVE + """
    await btn.click(); await pick('none'); btn.click(); await settle();
    await waiting('/leave').fail();
    await btn.click(); await pick('none');
    assert.ok(btn.textContent.includes('without an owner'));
    btn.click(); await settle();
    assert.deepEqual(waiting('/leave').body, { no_owner: true });
    """)


# --- medium findings ----------------------------------------------------------

def test_the_block_button_tells_a_screen_reader_what_it_does_now():
    run("""
    const box = app._buildMemberModerationControls({}, { user_id: 9, name: 'Sam' });
    const b = button(box, 'Block');
    b.click(); await settle(); await waiting('/api/blocks/9', 'PUT').reply(204);
    assert.equal(b.textContent, 'Unblock'); assert.equal(b.getAttribute('aria-label'), 'Unblock Sam');
    b.click(); await settle(); await waiting('/api/blocks/9', 'DELETE').reply(204);
    assert.equal(b.getAttribute('aria-label'), 'Block Sam');
    """)


def test_a_failed_decisions_load_does_not_say_there_are_none():
    run("""
    const host = document.getElementById('moderation-panel'); host.hidden = true;
    app.openModerationDecisions(); await settle();
    await waiting('/api/moderation/decisions').reply(500, {}); await waiting('/api/appeals').reply(200, []);
    assert.ok(!host.textContent.includes('No decisions have been made'), host.textContent);
    assert.ok(host.textContent.includes('Try again'));
    """)


def test_a_failed_appeal_keeps_what_was_written():
    run("""
    const card = document.createElement('div'); document.body.appendChild(card);
    card.appendChild(app._buildAppealForm({ decision_id: 3 }, card));
    const input = card.walk().find(e => e.tagName === 'TEXTAREA'); input.value = 'my long reason';
    const send = button(card, 'Appeal this');
    send.click(); await settle(); await waiting('/api/appeals', 'POST').fail();
    assert.ok(card.contains(input) && input.value === 'my long reason');
    assert.ok(card.textContent.includes('did not send'));
    send.click(); await settle(); await waiting('/api/appeals', 'POST').reply(201, {});
    assert.ok(card.textContent.includes('Appeal submitted') && !card.contains(input));
    """)


def test_keep_my_account_is_off_once_deletion_has_started():
    run("""
    app.openDeleteAccount();
    const keep = button(document.body, 'Keep my account'), go = button(document.body, 'Delete everything');
    document.body.walk().find(e => e.className === 'danger-input').value = 'pw';
    go.click(); await settle();
    assert.equal(keep.disabled, true);
    await waiting('/api/me', 'DELETE').reply(403, {});
    assert.equal(keep.disabled, false);
    """)


def test_a_priced_filter_still_needs_two_taps_after_the_composer_closes():
    run("""
    app._photoAcorns = 50; const note = document.createElement('p'), f = { key: 'frosty', name: 'Frosty', cost: 5 };
    await app._offerFilterPurchase(f, note, () => {}, () => {});
    app._closePhotoComposer();
    app._offerFilterPurchase(f, note, () => {}, () => {}); await settle();
    assert.ok(!calls.some(c => c.url.includes('/unlock')), 'spent on one tap');
    """)


def test_a_team_message_that_fails_comes_back_to_the_box():
    run("""
    app.openTeamPanel({ id: 7, name: 'Family', member_count: 2, campfire_stage: 'x', total_team_missions: 1 });
    app._teamPanelInput.value = 'long message'; app._submitTeamMessage(); await settle();
    await waiting('/messages', 'POST').fail();
    assert.equal(app._teamPanelInput.value, 'long message');
    app._submitTeamMessage(); await settle(); app._teamPanelInput.value = 'next one';
    await waiting('/messages', 'POST').fail();
    assert.equal(app._teamPanelInput.value, 'next one');      // never over newer typing
    """)


def test_a_failed_challenge_says_so_and_a_double_tap_sends_one():
    run("""
    const overlay = document.createElement('div'); document.body.appendChild(overlay);
    app._sendChallenge(7, 'squats', null, overlay); app._sendChallenge(7, 'planks', null, overlay); await settle();
    assert.equal(calls.filter(c => c.url.endsWith('/challenges')).length, 1);
    await waiting('/challenges').fail();
    assert.ok(document.body.contains(overlay) && overlay.textContent.includes('Try again'));
    app._sendChallenge(7, 'squats', null, overlay); await settle();
    await waiting('/challenges').reply(201, { sender_type: 'user', body: '', created_at: '2026-12-01T00:00:00' });
    assert.ok(!document.body.contains(overlay));
    """)


def test_a_second_question_waits_for_the_first():
    run("""
    app._askRickieAllowed = () => true; app._rickieOff = () => false;
    app.openCoach({ type: 'general' });
    app._sendCoachMessage('one', { type: 'general' }); app._sendCoachMessage('two', { type: 'general' }); await settle();
    assert.equal(calls.filter(c => c.url === '/api/coach').length, 1);
    """)


def test_a_child_who_logs_out_of_the_locked_sheet_leaves_the_device_flagged():
    run("""
    app.openLockedAccount('locked');
    await button(document.body, app.AGE_COPY.logout).click();
    assert.equal(app.localStorage.getItem('sf_age_gate'), '1');
    """)


# --- kids.js #1 and #2 --------------------------------------------------------

KIDS = """
app.crypto = { getRandomValues() {} };
const evening = new Date(2026, 11, 20, 20).getTime();
setNow(evening);
document.getElementById('kids-content').textContent = JSON.stringify({ exercises: {
    a: [{ key: 'squat', name: 'Squat', image_url: '', reps_or_duration: '5', instructions: 'x' }],
    b: [{ key: 'plank', name: 'Plank', image_url: '', reps_or_duration: '5', instructions: 'x' }] },
    discoveries: [], jokes: [] });
const stored = () => JSON.parse(app.localStorage.getItem('sf_kids_v1'));
const tick = key => document.getElementById('kids-moves').children.find(li => li.attrs['data-key'] === key)
    .walk().find(e => e.tagName === 'BUTTON');
load('kids.js');
"""


def test_kids_mode_data_deleted_in_one_tab_stays_deleted():
    run("""
    await tick('squat').click();
    app.localStorage.removeItem('sf_kids_v1');                  // the other tab deleted it
    await tick('plank').click();
    assert.deepEqual(stored().days, { '2026-12-20': ['plank'] });
    """, KIDS)


def test_kids_mode_keeps_what_another_tab_ticked():
    run("""
    app.localStorage.setItem('sf_kids_v1', JSON.stringify({ v: 1, best: 4, days: { '2026-12-20': ['squat'] } }));
    await tick('plank').click();
    assert.deepEqual(stored().days, { '2026-12-20': ['squat', 'plank'] });
    assert.equal(stored().best, 4);
    """, KIDS)


def test_kids_mode_still_works_when_storage_does_not():
    """Passed before too: progress lives in the page when nothing can be saved."""
    run("""
    app.localStorage.setItem = () => { throw new Error('full'); };
    await tick('squat').click(); await tick('plank').click();
    assert.equal(document.getElementById('kids-acorns').textContent, '2');
    """, KIDS)


def test_kids_mode_left_open_overnight_does_not_touch_yesterday():
    run("""
    await tick('squat').click();
    setNow(evening + 12 * 3600000);
    await tick('squat').click();                                 // the stale "Done! (tap to undo)"
    assert.deepEqual(stored().days, { '2026-12-20': ['squat'] });
    assert.equal(tick('squat').textContent, 'I did it!');        // the new day is on screen
    await tick('squat').click();
    assert.deepEqual(stored().days, { '2026-12-20': ['squat'], '2026-12-21': ['squat'] });
    """, KIDS)


def test_kids_mode_changes_day_when_the_page_is_looked_at_again():
    run("""
    await tick('squat').click();
    setNow(evening + 12 * 3600000);
    await document.fire('visibilitychange');
    assert.equal(tick('squat').textContent, 'I did it!');
    """, KIDS)
