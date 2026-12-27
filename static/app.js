// ── Service Worker ────────────────────────────────────────────────────────────
if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(function () {
        // Registration failed — app still works without PWA features
    });
}

// ── PWA Install Prompt ────────────────────────────────────────────────────────
var _deferredInstallPrompt = null;

window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    _deferredInstallPrompt = e;
    // The install card's click handler reads _deferredInstallPrompt fresh each
    // time, so a late-firing event is already picked up automatically. Still
    // safe to call in case the card hasn't initialized yet on this load.
    updateInstallCard();
});

function _isStandalone() {
    return window.matchMedia('(display-mode: standalone)').matches ||
           window.navigator.standalone === true;
}

function _isIOSSafari() {
    var ua = navigator.userAgent;
    return /iphone|ipad|ipod/i.test(ua) &&
           /safari/i.test(ua) &&
           !/chrome|crios|fxios|edgios/i.test(ua);
}

function _isAndroidChrome() {
    var ua = navigator.userAgent;
    return /android/i.test(ua) && /chrome/i.test(ua) &&
           !/edg|opr|samsungbrowser|firefox/i.test(ua);
}

// ── Retention prompts ─────────────────────────────────────────────────────────
// Called once per dashboard session. Refreshes the install card and shows the
// notification ask. Never shown to guests. The notification ask stores a
// localStorage flag after being acted on so it never appears again; the
// install card has no such flag — it should reflect current install state
// every time the dashboard loads.
//
// The notification ask is withheld until the user has completed at least one
// mission ever — a brand-new user should see the app deliver value before
// being asked for a permission, not get a permission prompt as the first
// thing they see on their very first dashboard load.

function _getOrCreatePromptsContainer() {
    var el = document.getElementById('retention-prompts');
    if (!el) {
        el = document.createElement('div');
        el.id = 'retention-prompts';
        // A one-time permission ask is not part of today. It lives in
        // Progress with the other utilities, so it never sits under the
        // mission taking up 124px of the screen a person came here to use.
        el.className = 'pane-progress';
        var main = document.querySelector('#dashboard-view main');
        if (main) main.appendChild(el);
    }
    return el;
}

function checkRetentionPrompts() {
    if (isGuest) return;
    updateInstallCard();
}

// ── Install card ──────────────────────────────────────────────────────────────
// Persistent (not dismissible) card on the dashboard, below Progress. Always
// shows the same app-level CTA — no browser-specific text up front. Only on
// click, if there's no real install prompt to trigger, do we expand
// platform-specific instructions (and only then does Chrome get named, and
// only for Android Chrome specifically).

function updateInstallCard() {
    var card = document.getElementById('install-card');
    if (!card) return;
    var btn = document.getElementById('install-card-btn');
    var instructions = document.getElementById('install-card-instructions');

    if (isGuest || _isStandalone()) {
        card.hidden = true;
        return;
    }

    card.hidden = false;
    btn.disabled = false;
    instructions.hidden = true;
    instructions.textContent = '';

    btn.onclick = function () {
        var captured = _deferredInstallPrompt;
        if (captured) {
            btn.disabled = true;
            fireEvent('install_prompt_accepted');
            _deferredInstallPrompt = null; // browsers only allow one call
            captured.prompt();
            captured.userChoice.then(function (choice) {
                if (choice.outcome === 'accepted') {
                    card.hidden = true;
                } else {
                    fireEvent('install_prompt_dismissed');
                    btn.disabled = false;
                    _showInstallInstructions(instructions); // prompt consumed — explain manually
                }
            }).catch(function () {
                btn.disabled = false;
            });
        } else {
            _showInstallInstructions(instructions);
        }
    };

    fireEvent('install_prompt_shown');
}

function _showInstallInstructions(instructions) {
    if (_isIOSSafari()) {
        instructions.textContent = 'Tap Share, then Add to Home Screen.';
    } else if (_isAndroidChrome()) {
        instructions.textContent = 'Install from Chrome menu: ⋮ → Install app or Add to Home screen.';
    } else {
        instructions.textContent = "Use your browser's install option or create shortcut option.";
    }
    instructions.hidden = false;
}

// ── No reminder ask ───────────────────────────────────────────────────────────
// There used to be a banner here: "Would you like a daily reminder for your
// mission?" Saying yes asked the browser for notification permission, and then
// nothing ever sent a reminder: there is no push subscription, no sender and
// no scheduled job (roadmap A9). A promise the app cannot keep is worse than no
// promise, so the ask is gone until reminder delivery exists (roadmap B4). The
// mission-complete notification below still works for anyone who granted
// permission before.

// ── Mission complete notification ─────────────────────────────────────────────

function _showMissionCompleteNotification() {
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    var today = new Date().toDateString();
    if (localStorage.getItem('sf_complete_notif_date') === today) return;
    localStorage.setItem('sf_complete_notif_date', today);
    fireEvent('notification_sent_completion');

    navigator.serviceWorker.ready.then(function (reg) {
        reg.showNotification('🔥 Nice work!', {
            body:  "Today's mission is complete.",
            icon:  '/static/icons/icon.svg',
            tag:   'streakfit-complete',
            renotify: false,
        });
    }).catch(function () {});
}

// ── User state ────────────────────────────────────────────────────────────────
// Set by loadUserPreferences() on every dashboard load. Streak data lives here
// rather than in the /api/daily response.
var currentUser = null;
// Who this person has blocked. Loaded with the team panel so the roster can
// offer Block or Unblock without a second round trip per row. The server
// enforces the block regardless of what this holds -- this is only the label.
var blockedUserIds = [];

// ── Guest state ───────────────────────────────────────────────────────────────
// In-memory only — intentionally resets on page refresh.
var isGuest = false;

// R2.7: invite code captured from a ?join=CODE link, consumed once by the
// Teams section's Join form (pre-filled, not auto-submitted -- joining a
// team is still a real choice the user has to make, not a side effect of
// clicking a link).
var _pendingJoinCode = null;
var guestCompleted = new Set();
var guestCompleteFired = false;

// The mission day this page is showing, as the server named it. Every write
// for the day sends it back, so a page left open past the end of the day is
// told so instead of being credited to the next day (D50). Guests keep their
// ticks on the device, keyed to the same day, so yesterday's ticks never count
// towards today (D70).
var currentMissionDate = null;
var guestMissionDate = null;
var _dayNotice = null;          // shown once at the top of the next render
// When the page may need the next day: how long the SERVER said the day had
// left, and when we heard it. Elapsed time is measured on the device; the
// device's idea of what time it is is never compared with the server's day,
// so a device clock that is wrong cannot make the page think the day ended.
var _dayLeftMs = 0;
var _dayLoadedMono = 0;
var _dayLoadedWall = 0;
var _dayEndTimer = null;
var _dayRefreshBackoff = 0;     // grows when a refresh finds the same day
var _dayRefreshNotBefore = 0;

// Picked once per page load, reused across re-renders — see renderJourneyCard's
// caller and the Rickie intro line below.
var _cachedGreetingLine = null;
// Held separately so finishing the mission changes what Rickie says rather
// than bolting a clause onto a line written for before it.
var _cachedDoneLine = null;

// ── Rickie's Journey ──────────────────────────────────────────────────────────
// Never guilt, never shame, never mention losing progress — only encouragement.
// Message pool lives in RICKIE_LINES (general + an occasional fun aside) so
// Rickie's Journey draws from the same voice as every other surface.
function _journeyMessageForToday() {
    var dayOfYear = Math.floor((Date.now() - new Date(new Date().getFullYear(), 0, 0)) / 86400000);
    // Deterministic per day (stable across re-renders, same as before) —
    // roughly one day in five pulls a lighter, funnier aside instead of
    // straight encouragement, so the card doesn't feel like it's reciting
    // the same seven lines on a loop. Quiet/minimal never get the fun pool.
    var pool = (_rickieAllowsFun() && dayOfYear % 5 === 0) ? RICKIE_LINES.fun : RICKIE_LINES.general;
    return pool[dayOfYear % pool.length];
}

function renderJourneyCard() {
    var journeyCard = document.getElementById('journey-card');
    if (!journeyCard || !currentUser) return;

    document.getElementById('journey-level').textContent = 'Level ' + (currentUser.level || 1);
    document.getElementById('journey-level-title').textContent = currentUser.level_title || 'Explorer';

    var xpIntoLevel = currentUser.xp_into_level || 0;
    var xpRequired  = currentUser.xp_required   || 100;
    var xpToNext    = currentUser.xp_to_next_level;
    if (xpToNext === undefined || xpToNext === null) xpToNext = xpRequired - xpIntoLevel;

    var pct = xpRequired > 0 ? Math.min(100, (xpIntoLevel / xpRequired) * 100) : 100;
    var fill = document.getElementById('journey-xp-fill');
    if (fill) fill.style.width = pct + '%';
    var track = document.querySelector('.journey-xp-track');
    if (track) track.setAttribute('aria-valuenow', Math.round(pct));

    // Say what they HAVE, not only what is missing.
    //
    // This read "107 XP to next level" and nothing else, so the one screen
    // that exists to show progress never stated the current figure. A bar with
    // no number on it is a mood, not a fact: a reviewer could not tell whether
    // they were at 13 XP or 113, and "107 to next level" on day one reads as a
    // wall rather than as a start. Naming the destination level matters too —
    // "next level" is abstract, "Level 2" is somewhere you can get to.
    var nextLevel = (currentUser.level || 1) + 1;
    document.getElementById('journey-xp-caption').textContent =
        xpIntoLevel + ' / ' + xpRequired + ' XP · ' + xpToNext + ' to Level ' + nextLevel;

    document.getElementById('journey-acorns-value').textContent = _acornsAvailable();
    _renderWeekStrip();
    var messageEl = document.getElementById('journey-message');
    if (_rickieNeutral()) {
        messageEl.hidden = true;
    } else {
        messageEl.hidden = false;
        messageEl.textContent = _journeyMessageForToday();
    }

    journeyCard.hidden = false;
}

// Spendable acorns, not lifetime earned. Showing a number the person cannot
// actually spend is the kind of small dishonesty that makes a reward feel fake.
function _acornsAvailable() {
    if (!currentUser) return 0;
    // Prefer the server's own figure; fall back to the subtraction for any
    // response that predates it. The subtraction silently returned LIFETIME
    // earnings for months because /api/me never sent acorns_spent, and a
    // missing field reads exactly like zero spent.
    if (typeof currentUser.acorns_available === 'number') {
        return currentUser.acorns_available;
    }
    var earned = currentUser.acorns_total || 0;
    var spent = currentUser.acorns_spent || 0;
    return Math.max(0, earned - spent);
}

// The last seven days as dots. "Am I actually getting anywhere" was previously
// answered with a level number and an XP bar, which is a claim rather than
// evidence. Days that happened glow; days that did not are simply plain —
// never red, never crossed out, never totted up.
function _renderWeekStrip() {
    var card = document.getElementById('journey-card');
    if (!card || !currentUser) return;
    var week = currentUser.recent_week;
    if (!week || !week.length) return;

    var existing = card.querySelector('.week-strip');
    if (existing) existing.remove();
    var oldCaption = card.querySelector('.week-caption');
    if (oldCaption) oldCaption.remove();

    var strip = document.createElement('div');
    strip.className = 'week-strip';
    week.forEach(function (day) {
        var cell = document.createElement('div');
        cell.className = 'week-day';
        var dot = document.createElement('span');
        dot.className = 'week-dot' + (day.done ? ' is-done' : '') + (day.is_today ? ' is-today' : '');
        dot.textContent = day.done ? '\u2713' : '';
        dot.setAttribute('role', 'img');
        dot.setAttribute('aria-label', day.date + (day.done ? ': mission done' : ''));
        var label = document.createElement('span');
        label.className = 'week-label';
        label.textContent = day.letter;
        cell.appendChild(dot);
        cell.appendChild(label);
        strip.appendChild(cell);
    });

    var caption = document.createElement('p');
    caption.className = 'week-caption';
    var moved = week.filter(function (d) { return d.done; }).length;
    // Always phrased as what happened. Never "you missed 3 days".
    caption.textContent = moved === 0
        ? 'This week is a fresh page.'
        : (moved === 7 ? 'Every day this week.' : moved + (moved === 1 ? ' day' : ' days') + ' moved this week.');

    var anchorEl = card.querySelector('.journey-acorns-row');
    if (anchorEl) {
        card.insertBefore(strip, anchorEl);
        card.insertBefore(caption, anchorEl);
    } else {
        card.appendChild(strip);
        card.appendChild(caption);
    }
}


// ── Teams (R2.2 Team List UI) ────────────────────────────────────────────────
// Read-only display of R2.1's team data, plus the create/join entry points.
//
// A "Team Rickie" card used to render above the real teams: a card styled
// like a team that was not one — no API call, no team id, no campfire, no
// membership row. It existed so a brand-new user's Teams tab did not look
// empty. Removed by owner decision (Option C, Sept 2026), because a card that
// looks like a team you are in, for a team that does not exist, is a claim the
// product cannot keep — and Rickie describing himself as "the starter team
// everybody can be part of" made the claim explicit.
//
// Rickie himself is untouched. He is a PERSONAL coach, reachable from the
// mission card, the insight card and the Coach panel, none of which are here.

var CAMPFIRE_STAGE_EMOJI = {
    'Kindling':    '✨',
    'Small Flame': '🔥',
    'Campfire':    '🔥',
    'Bonfire':     '🔥',
    'Beacon':      '🔥'
};

async function loadTeams() {
    var container = document.getElementById('teams-list');
    if (!container) return;

    if (isGuest) {
        renderTeamsSection({ guest: true });
        updateTeamPaneVisibility(0);
        return;
    }

    renderTeamsSection({ loading: true });

    var result = await api('/api/teams');
    if (result && result.status === 403 && result.data
            && result.data.error === 'capability_denied') {
        renderTeamsSection({ unavailable: result.data });
        updateTeamPaneVisibility(0);
        return;
    }
    if (!result) return;                   // for the previous account
    if (result.status !== 200) {
        renderTeamsSection({ error: true });
        return;
    }

    renderTeamsSection({ teams: result.data });
    updateTeamPaneVisibility((result.data || []).length);
}

// The server refused teams for this account (age policy). Says why, and when
// the age question is unanswered, offers it. Never a team card.
function _buildTeamsUnavailableCard(info) {
    var wrap = document.createElement('div');
    wrap.className = 'teams-error-state';
    var msg = document.createElement('p');
    msg.textContent = info.message || AGE_COPY.featureUnavailable;
    wrap.appendChild(msg);
    if (info.age_required) {
        var answer = document.createElement('button');
        answer.className = 'btn-primary teams-retry-btn';
        answer.textContent = AGE_COPY.answerNow;
        answer.onclick = openAgeQuestion;
        wrap.appendChild(answer);
    }
    return wrap;
}

function renderTeamsSection(state) {
    var container = document.getElementById('teams-list');
    if (!container) return;
    container.innerHTML = '';

    if (state.guest) {
        container.appendChild(_buildGuestTeamsPreview());
        return;
    }

    if (state.unavailable) {
        container.appendChild(_buildTeamsUnavailableCard(state.unavailable));
        return;
    }

    if (state.loading) {
        var loading = document.createElement('div');
        loading.className = 'state-loading';
        loading.innerHTML = '<div class="spinner"></div><p>Loading teams…</p>';
        container.appendChild(loading);
        return;
    }

    if (state.error) {
        var errWrap = document.createElement('div');
        errWrap.className = 'teams-error-state';
        var errMsg = document.createElement('p');
        errMsg.className = 'error';
        errMsg.textContent = "Couldn't load teams — try again in a moment.";
        var retryBtn = document.createElement('button');
        retryBtn.className = 'btn-primary teams-retry-btn';
        retryBtn.textContent = 'Retry';
        retryBtn.onclick = loadTeams;
        errWrap.appendChild(errMsg);
        errWrap.appendChild(retryBtn);
        container.appendChild(errWrap);
        return;
    }

    var teams = state.teams || [];
    _setTeamsSubtitle(teams.length > 0);
    teams.forEach(function (team) {
        container.appendChild(_buildTeamCard(team));
    });
    container.appendChild(_buildTeamActionsCard(teams.length > 0));
    _appendPendingJoinRequests(container);
}

// "Who you're building this with" is true of a populated tab and a small lie
// on an empty one — it sat directly above "Teams are optional" and asserted
// there were people, which is the same shape of claim the Team Rickie card
// was making. The heading has to agree with the card underneath it.
function _setTeamsSubtitle(hasTeams) {
    var el = document.getElementById('teams-subtitle');
    if (!el) return;
    el.textContent = hasTeams
        ? "Who you're building this with"
        : 'Optional — StreakFit works on your own';
}

// R2.3 Campfire MVP: patches already-rendered team cards in place from the
// completion response's team_campfire_updates, so a mission completion shows
// up immediately without re-fetching the whole teams list. A page reload
// would show the same numbers anyway — GET /api/teams always computes them
// fresh — this is purely so the user doesn't have to reload to see it.
function _applyCampfireUpdates(updates) {
    if (!updates || !updates.length) return;
    updates.forEach(function (u) {
        var card = document.querySelector('.team-card[data-team-id="' + u.team_id + '"]');
        if (!card) return;
        var statsEl = card.querySelector('.team-card-stats');
        if (!statsEl) return;
        var stageEmoji = CAMPFIRE_STAGE_EMOJI[u.stage] || '✨';
        statsEl.textContent = stageEmoji + ' ' + u.stage + ' · ' +
            u.total_team_missions + (u.total_team_missions === 1 ? ' log' : ' logs');
    });
}

// Compared against what this device last saw. Deliberately not a server-side
// read receipt: nobody needs to know who has looked at what, and a family app
// should not quietly build that.
function _teamSeenKey(teamId) { return 'sf_team_seen_' + teamId; }

function _teamHasNewActivity(team) {
    if (!team.last_activity_at) return false;
    var seen = null;
    try { seen = localStorage.getItem(_teamSeenKey(team.id)); } catch (e) { return false; }
    if (!seen) return false;           // never opened it: not "new", just new to them
    var latest = _parseServerTime(team.last_activity_at);
    return !!latest && latest > new Date(seen);
}

function _markTeamSeen(teamId) {
    try { localStorage.setItem(_teamSeenKey(teamId), new Date().toISOString()); } catch (e) { /* private mode */ }
}

function _buildTeamCard(team) {
    var card = document.createElement('div');
    card.className = 'team-card';
    card.dataset.teamId = team.id;

    var header = document.createElement('div');
    header.className = 'team-card-header';

    var titleWrap = document.createElement('div');
    var title = document.createElement('p');
    title.className = 'team-card-title';
    title.textContent = team.name;
    titleWrap.appendChild(title);

    var meta = document.createElement('p');
    meta.className = 'team-card-meta';
    meta.textContent = team.member_count + (team.member_count === 1 ? ' member' : ' members');
    titleWrap.appendChild(meta);

    header.appendChild(titleWrap);
    card.appendChild(header);

    var stats = document.createElement('p');
    stats.className = 'team-card-stats';
    var stageEmoji = CAMPFIRE_STAGE_EMOJI[team.campfire_stage] || '✨';
    stats.textContent = stageEmoji + ' ' + team.campfire_stage + ' · ' +
        team.total_team_missions + (team.total_team_missions === 1 ? ' log' : ' logs');
    card.appendChild(stats);

    // The same-day witness line: the one thing you actually open the app to
    // find out about the people you share a campfire with. A count of who
    // moved, never a list of who didn't.
    var moved = document.createElement('p');
    moved.className = 'team-card-witness';
    var movedToday = team.moved_today || 0;
    if (movedToday > 0) {
        moved.classList.add('has-moved');
        moved.textContent = movedToday === team.member_count
            ? (team.member_count === 1 ? '\u2713 You moved today' : '\u2713 Everyone moved today')
            : '\u2713 ' + movedToday + ' of ' + team.member_count + ' moved today';
    } else {
        moved.textContent = 'No one has logged a mission yet today';
    }
    card.appendChild(moved);

    // "Something happened while I wasn't here." A dot, never a count: a rising
    // number is an anxiety mechanic, and this product does not use those. Read
    // state lives in localStorage on the device, so the server never has to
    // track who has seen what.
    if (_teamHasNewActivity(team)) {
        var isNew = document.createElement('p');
        isNew.className = 'team-card-new';
        isNew.textContent = 'New since you were here';
        card.appendChild(isNew);
    }

    // A challenge waiting is the single best reason to open the app tomorrow,
    // so it says so here rather than hiding two taps inside the chat tab.
    if (team.open_challenges > 0) {
        var waiting = document.createElement('p');
        waiting.className = 'team-card-challenge';
        waiting.textContent = '\u26A1 ' + team.open_challenges
            + (team.open_challenges === 1 ? ' challenge waiting' : ' challenges waiting');
        card.appendChild(waiting);
    }

    var openBtn = document.createElement('button');
    openBtn.className = 'team-card-open-btn team-card-open-btn-active';
    openBtn.textContent = team.open_challenges > 0 ? 'Take it on' : 'Open';
    // "Take it on" goes where the challenge is: its card lives in the thread,
    // on the panel's second tab. Opening on the Campfire tab left the person
    // looking for what the button had just promised.
    openBtn.addEventListener('click', function () {
        openTeamPanel(team, { showChat: team.open_challenges > 0 });
    });
    card.appendChild(openBtn);

    return card;
}

// R2.7 Complete Team Onboarding Path — Create/Join are wired to the existing
// R2.1 backend routes (POST /api/teams, GET /api/teams/lookup/<code>,
// POST /api/teams/<id>/join). One shared card/form pair handles both the
// zero-teams empty state and the "add another team" case once a user
// already has teams, so there's exactly one implementation of this logic,
// not two.
// With no teams this is the WHOLE Teams tab, so it has to stand on its own —
// it used to sit under a Team Rickie card that made the tab look populated.
//
// It says teams are optional in as many words. That is not softening: the
// product is solo-first by design, the Team tab is hidden until somebody has
// a team or asks for one, and a person who reads this and closes it has used
// StreakFit correctly. An empty state that implies you are missing out is the
// same mistake as a card for a team nobody is in.
// Requests this person is still waiting on (tester round 2, NS8): shown after
// a reload too, not only in the moment the request is sent.
function _appendPendingJoinRequests(container) {
    api('/api/me/join-requests').then(function (res) {
        if (!res || res.status !== 200 || !res.data) return;
        if (!container.isConnected) return;
        // Tester round 3: a card left from before (the request was approved,
        // declined or cancelled since) goes when the list comes back empty.
        var old = document.getElementById('team-pending-requests');
        if (old) old.remove();
        if (!res.data.length) return;
        var wrap = document.createElement('div');
        wrap.className = 'team-card team-pending-requests';
        wrap.id = 'team-pending-requests';
        wrap.setAttribute('role', 'status');
        res.data.forEach(function (r) {
            var line = document.createElement('p');
            line.className = 'team-card-meta team-pending-line';
            line.textContent = 'Request sent to join \u201c' + r.team_name
                + '\u201d. Waiting for the team\u2019s owner to let you in.';
            wrap.appendChild(line);
        });
        container.insertBefore(wrap, container.firstChild);
    });
}

function _buildTeamActionsCard(hasTeams) {
    var card = document.createElement('div');
    card.className = 'team-card team-empty-card';

    var title = document.createElement('p');
    title.className = 'team-card-title';
    title.textContent = hasTeams ? 'Create or join another team' : 'Teams are optional';
    card.appendChild(title);

    if (!hasTeams) {
        var sub = document.createElement('p');
        sub.className = 'team-card-meta';
        sub.textContent = _rickieNeutral()
            ? 'Your streak is yours either way. A team just lets people you know see it.'
            : "Your streak is yours either way — this works perfectly well on your own. "
              + "A team is for people you already know: they see that you showed up, "
              + "and you see that they did.";
        card.appendChild(sub);
    }

    var btnRow = document.createElement('div');
    btnRow.className = 'team-empty-btn-row';

    var createBtn = document.createElement('button');
    createBtn.type = 'button';
    createBtn.className = 'team-card-open-btn team-card-open-btn-active';
    createBtn.textContent = 'Create a team';

    var joinBtn = document.createElement('button');
    joinBtn.type = 'button';
    joinBtn.className = 'team-card-open-btn team-card-open-btn-active';
    joinBtn.textContent = 'Join a team';

    btnRow.appendChild(createBtn);
    btnRow.appendChild(joinBtn);
    card.appendChild(btnRow);

    var createForm = _buildCreateTeamForm();
    var joinForm = _buildJoinTeamForm();
    createForm.hidden = true;
    joinForm.hidden = true;
    card.appendChild(createForm);
    card.appendChild(joinForm);

    createBtn.addEventListener('click', function () {
        joinForm.hidden = true;
        createForm.hidden = !createForm.hidden;
        if (!createForm.hidden) createForm.querySelector('input').focus();
    });
    joinBtn.addEventListener('click', function () {
        createForm.hidden = true;
        joinForm.hidden = !joinForm.hidden;
        if (!joinForm.hidden) joinForm.querySelector('input').focus();
    });

    // Arrived via a ?join=CODE link -- open the Join form pre-filled, but
    // still require the explicit Join click (see _pendingJoinCode's note).
    if (_pendingJoinCode) {
        joinForm.querySelector('input').value = _pendingJoinCode;
        _pendingJoinCode = null;
        createForm.hidden = true;
        joinForm.hidden = false;
    }

    return card;
}

function _buildCreateTeamForm() {
    var wrap = document.createElement('div');
    wrap.className = 'team-inline-form';

    var row = document.createElement('div');
    row.className = 'input-row';

    var input = document.createElement('input');
    input.type = 'text';
    input.placeholder = 'Team name, e.g. Hill Family';
    input.maxLength = 100;
    input.setAttribute('autocomplete', 'off');

    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn-primary';
    btn.textContent = 'Create';

    row.appendChild(input);
    row.appendChild(btn);

    var errorEl = document.createElement('p');
    errorEl.className = 'error';

    wrap.appendChild(row);
    wrap.appendChild(errorEl);

    function submit() {
        var name = input.value.trim();
        if (!name) {
            errorEl.textContent = 'Team name is required';
            return;
        }
        _submitCreateTeam(name, btn, input, errorEl);
    }

    btn.addEventListener('click', submit);
    input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') submit();
    });

    return wrap;
}

function _buildJoinTeamForm() {
    var wrap = document.createElement('div');
    wrap.className = 'team-inline-form';

    var row = document.createElement('div');
    row.className = 'input-row';

    var input = document.createElement('input');
    input.type = 'text';
    input.placeholder = 'Invite code';
    input.maxLength = 8;
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('autocapitalize', 'characters');

    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn-primary';
    btn.textContent = 'Join';

    row.appendChild(input);
    row.appendChild(btn);

    var errorEl = document.createElement('p');
    errorEl.className = 'error';

    wrap.appendChild(row);
    wrap.appendChild(errorEl);

    function submit() {
        var code = input.value.trim().toUpperCase();
        if (!code) {
            errorEl.textContent = 'Invite code is required';
            return;
        }
        _submitJoinTeam(code, btn, input, errorEl);
    }

    btn.addEventListener('click', submit);
    input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') submit();
    });

    return wrap;
}

async function _submitCreateTeam(name, btn, input, errorEl) {
    errorEl.textContent = '';
    btn.disabled = true;
    input.disabled = true;

    var result = await api('/api/teams', 'POST', { name: name });

    if (!result || result.status !== 201) {
        btn.disabled = false;
        input.disabled = false;
        errorEl.textContent = (result && result.data && result.data.error) || "Couldn't create team — try again.";
        return;
    }

    _showTeamCreatedSuccess(result.data.team);
}

async function _submitJoinTeam(code, btn, input, errorEl) {
    errorEl.textContent = '';
    errorEl.className = 'error';
    errorEl.removeAttribute('role');
    btn.disabled = true;
    input.disabled = true;

    // The code alone isn't enough to call /join (which is keyed by team_id
    // in the URL) -- lookup resolves code -> team_id first. join_team still
    // independently re-validates the same code against that team_id server
    // side, so this isn't a shortcut around that check, just two calls
    // instead of one.
    var lookup = await api('/api/teams/lookup/' + encodeURIComponent(code));
    if (!lookup || lookup.status !== 200) {
        btn.disabled = false;
        input.disabled = false;
        errorEl.textContent = (lookup && lookup.data && lookup.data.error) || 'Invalid invite code';
        return;
    }

    var result = await api('/api/teams/' + lookup.data.team_id + '/join', 'POST', { code: code });

    if (result && result.status === 202) {
        // A team with a teen in it: the owner lets people in (2026-12-18).
        // Good news, so not in the red error style (tester round 2, NS8).
        btn.disabled = false;
        input.disabled = false;
        input.value = '';
        errorEl.className = 'join-request-sent';
        errorEl.setAttribute('role', 'status');
        errorEl.textContent = result.data.message || "Request sent. The team's owner will let you in.";
        _appendPendingJoinRequests(document.getElementById('teams-list'));
        return;
    }

    if (!result || result.status !== 200) {
        btn.disabled = false;
        input.disabled = false;
        errorEl.textContent = (result && result.data && result.data.error) || "Couldn't join team — try again.";
        return;
    }

    await loadTeams();
}

// GET /api/teams (used to refresh the list right after this) never returns
// invite_code -- only POST /api/teams's create response does, once, at
// creation time -- so this transient card is the only chance to show it
// before the user would have to fall back to Rotate Invite Code later.
function _showTeamCreatedSuccess(team) {
    var container = document.getElementById('teams-list');
    if (!container) return;

    var actionsCard = container.querySelector('.team-empty-card');
    if (actionsCard) actionsCard.hidden = true;

    var card = document.createElement('div');
    card.className = 'team-card team-created-success';

    var title = document.createElement('p');
    title.className = 'team-card-title';
    title.textContent = '🎉 ' + team.name + ' created!';
    card.appendChild(title);

    var sub = document.createElement('p');
    sub.className = 'team-card-meta';
    sub.textContent = 'Share this so others can join:';
    card.appendChild(sub);

    var codeEl = document.createElement('p');
    codeEl.className = 'team-invite-code';
    codeEl.textContent = team.invite_code;
    card.appendChild(codeEl);

    var btnRow = document.createElement('div');
    btnRow.className = 'team-empty-btn-row';

    var copyBtn = document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'btn-primary';
    copyBtn.textContent = 'Copy Link';
    copyBtn.addEventListener('click', function () {
        var link = window.location.origin + '/?join=' + team.invite_code;
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(link).then(function () {
                copyBtn.textContent = 'Copied!';
                setTimeout(function () { copyBtn.textContent = 'Copy Link'; }, 1500);
            });
        }
    });

    var doneBtn = document.createElement('button');
    doneBtn.type = 'button';
    doneBtn.className = 'retention-btn retention-btn-ghost';
    doneBtn.textContent = 'Done';
    doneBtn.addEventListener('click', loadTeams);

    btnRow.appendChild(copyBtn);
    btnRow.appendChild(doneBtn);
    card.appendChild(btnRow);

    // First in the list. This used to be inserted after the Team Rickie card
    // when one was present; with that card gone there is nothing above the
    // real teams, so the freshly created team's invite belongs at the top.
    container.insertBefore(card, container.firstChild);
}

function _buildGuestTeamsPreview() {
    var card = document.createElement('div');
    card.className = 'team-card team-guest-card';

    var title = document.createElement('p');
    title.className = 'team-card-title';
    title.textContent = 'Sign up to build teams with Rickie.';
    card.appendChild(title);

    return card;
}

// ── Team Panel (R2.5 Team Chat MVP) ──────────────────────────────────────────
// Tiny team-scoped chat on top of the existing team_message table. No DMs, no
// global chat, no attachments, no edit/delete, no read receipts, no
// notifications -- just a message list and an input box, plus a row of quick
// reaction buttons that are just short messages under the hood.

var TEAM_QUICK_REACTIONS = ['❤️', '🔥', '🎉', '💪', '😂', '🧠'];

var _teamPanelOverlay  = null;
var _teamPanelThread   = null;
var _teamPanelInput    = null;
// Owner decision #1 (2026-11-14/15): a team with no owner is read-only. The
// server refuses every new post (403 team_read_only); the panel hides the
// composer and says why. The same words as the server's TEAM_OWNERLESS_NOTICE
// (a test keeps them identical); the server's copy wins when it sends one.
var TEAM_OWNERLESS_NOTICE = "This team has no owner right now, so it's read-only: "
    + 'nobody can post, share photos, start or complete challenges, or join, and '
    + 'missions no longer add to its campfire. You can still read '
    + 'everything, report a problem, leave the team or delete your account. '
    + "StreakFit can't give a team a new owner yet, so it may stay read-only with "
    + 'no end date.';
var _teamPanelInputRow = null;
var _teamPanelReactionRow = null;
var _teamPanelReadOnlyNote = null;

function _applyTeamReadOnly(readOnly, noticeText) {
    if (_teamPanelInputRow) _teamPanelInputRow.style.display = readOnly ? 'none' : '';
    if (_teamPanelReactionRow) _teamPanelReactionRow.style.display = readOnly ? 'none' : '';
    if (_teamPanelReadOnlyNote) {
        _teamPanelReadOnlyNote.style.display = readOnly ? '' : 'none';
        _teamPanelReadOnlyNote.textContent = noticeText || TEAM_OWNERLESS_NOTICE;
    }
}
var _teamPanelSendBtn  = null;
// Mirrors data.is_creator for the open panel: the creator may remove any
// photo, the same narrow safety exception they already have for members and
// the invite code. Reset on close so it can't leak into the next team.
var _teamPanelIsCreator = false;
var _teamPanelChatPane = null;
var _teamPanelMembers = [];
// False while the backlog paints, so only genuinely new messages animate.
var _teamThreadPainted = false;
var _teamPanelTeamId   = null;
var _teamPanelInfo     = null;
var _teamPanelMeta     = null;
var _teamPanelStats    = null;

function openTeamPanel(team, opts) {
    _teamPanelTeamId = team.id;

    if (!_teamPanelOverlay) {
        _teamPanelOverlay = document.createElement('div');
        _teamPanelOverlay.className = 'team-panel-overlay';
        _teamPanelOverlay.setAttribute('role', 'dialog');
        _teamPanelOverlay.setAttribute('aria-modal', 'true');
        _teamPanelOverlay.addEventListener('click', function (e) {
            if (e.target === _teamPanelOverlay) closeTeamPanel();
        });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && _teamPanelOverlay.classList.contains('open')) {
                closeTeamPanel();
            }
        });
        document.body.appendChild(_teamPanelOverlay);
    }

    _teamPanelOverlay.innerHTML = '';

    var panel = document.createElement('div');
    panel.className = 'team-panel';

    var closeBtn = document.createElement('button');
    closeBtn.className = 'team-panel-close';
    closeBtn.setAttribute('aria-label', 'Close');
    closeBtn.textContent = '✕';
    closeBtn.addEventListener('click', closeTeamPanel);
    panel.appendChild(closeBtn);

    var title = document.createElement('h2');
    title.className = 'team-panel-title';
    title.textContent = team.name;
    panel.appendChild(title);

    _teamPanelMeta = document.createElement('p');
    _teamPanelMeta.className = 'team-panel-meta';
    _teamPanelMeta.textContent = team.member_count + (team.member_count === 1 ? ' member' : ' members');
    panel.appendChild(_teamPanelMeta);

    _teamPanelStats = document.createElement('p');
    _teamPanelStats.className = 'team-panel-stats';
    var stageEmoji = CAMPFIRE_STAGE_EMOJI[team.campfire_stage] || '✨';
    _teamPanelStats.textContent = stageEmoji + ' ' + team.campfire_stage + ' · ' +
        team.total_team_missions + (team.total_team_missions === 1 ? ' log' : ' logs');
    panel.appendChild(_teamPanelStats);

    // Two panes rather than one long scroll. With photos in the thread, the
    // single-column panel left the thread a 160px window at the bottom of an
    // 877px sheet -- too small to actually look at a picture in. This is the
    // Campfire / Team Chat split the UI baseline already described, done with
    // the least machinery that works.
    var tabs = document.createElement('div');
    tabs.className = 'team-panel-tabs';
    tabs.setAttribute('role', 'tablist');
    panel.appendChild(tabs);

    _teamPanelInfo = document.createElement('div');
    _teamPanelInfo.className = 'team-panel-info team-panel-pane';
    panel.appendChild(_teamPanelInfo);

    var chatPane = document.createElement('div');
    chatPane.className = 'team-panel-pane team-panel-chat-pane';
    chatPane.hidden = true;
    panel.appendChild(chatPane);

    _teamPanelThread = document.createElement('div');
    _teamPanelThread.className = 'team-panel-thread';
    chatPane.appendChild(_teamPanelThread);

    var paneTabs = [
        { label: '\uD83D\uDD25 Campfire', pane: _teamPanelInfo },
        { label: '\uD83D\uDCF7 Photos & Chat', pane: chatPane },
    ];
    paneTabs.forEach(function (t, i) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'team-panel-tab' + (i === 0 ? ' is-active' : '');
        btn.setAttribute('role', 'tab');
        btn.setAttribute('aria-selected', String(i === 0));
        btn.textContent = t.label;
        btn.addEventListener('click', function () {
            paneTabs.forEach(function (other, j) {
                other.pane.hidden = j !== i;
                var b = tabs.children[j];
                b.classList.toggle('is-active', j === i);
                b.setAttribute('aria-selected', String(j === i));
            });
            if (i === 1 && _teamPanelThread) {
                _teamPanelThread.scrollTop = _teamPanelThread.scrollHeight;
            }
        });
        tabs.appendChild(btn);
        t.pane.setAttribute('role', 'tabpanel');
    });
    _teamPanelChatPane = chatPane;
    if (opts && opts.showChat && tabs.children[1]) tabs.children[1].click();

    var reactionRow = document.createElement('div');
    reactionRow.className = 'team-panel-reaction-row';
    TEAM_QUICK_REACTIONS.forEach(function (emoji) {
        var btn = document.createElement('button');
        btn.className = 'team-panel-reaction-btn';
        btn.type = 'button';
        btn.textContent = emoji;
        btn.addEventListener('click', function () { _sendTeamMessage(emoji); });
        reactionRow.appendChild(btn);
    });
    chatPane.appendChild(reactionRow);
    _teamPanelReactionRow = reactionRow;

    _teamPanelReadOnlyNote = document.createElement('p');
    _teamPanelReadOnlyNote.className = 'team-ownerless-notice';
    _teamPanelReadOnlyNote.setAttribute('role', 'status');
    chatPane.appendChild(_teamPanelReadOnlyNote);

    var inputRow = document.createElement('div');
    inputRow.className = 'team-panel-input-row';

    _teamPanelInput = document.createElement('input');
    _teamPanelInput.type = 'text';
    _teamPanelInput.className = 'team-panel-input';
    _teamPanelInput.placeholder = 'Message your team…';
    _teamPanelInput.maxLength = 240;
    _teamPanelInput.setAttribute('autocomplete', 'off');
    _teamPanelInput.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') _submitTeamMessage();
    });

    _teamPanelSendBtn = document.createElement('button');
    _teamPanelSendBtn.className = 'btn-primary team-panel-send';
    _teamPanelSendBtn.textContent = 'Send';
    _teamPanelSendBtn.addEventListener('click', _submitTeamMessage);

    // Camera first. `capture="environment"` makes a phone open the camera
    // straight away instead of a file browser, and accept="image/*" still
    // leaves "choose an existing one" available underneath it.
    var photoBtn = document.createElement('button');
    photoBtn.type = 'button';
    photoBtn.className = 'team-panel-photo-btn';
    photoBtn.setAttribute('aria-label', 'Share a photo with your team');
    photoBtn.textContent = '\uD83D\uDCF7';
    photoBtn.addEventListener('click', function () { _photoInput.click(); });

    var _photoInput = document.createElement('input');
    _photoInput.type = 'file';
    _photoInput.accept = 'image/*';
    _photoInput.setAttribute('capture', 'environment');
    _photoInput.className = 'visually-hidden';
    _photoInput.addEventListener('change', function () {
        var file = _photoInput.files && _photoInput.files[0];
        _photoInput.value = '';        // so picking the same file twice re-fires
        if (file) openPhotoComposer(file);
    });

    var challengeBtn = document.createElement('button');
    challengeBtn.type = 'button';
    challengeBtn.className = 'team-panel-photo-btn';
    challengeBtn.setAttribute('aria-label', 'Challenge your team to move');
    challengeBtn.textContent = '\u26A1';
    challengeBtn.addEventListener('click', function () { openChallengePicker(team.id); });

    inputRow.appendChild(challengeBtn);
    inputRow.appendChild(photoBtn);
    inputRow.appendChild(_photoInput);
    inputRow.appendChild(_teamPanelInput);
    inputRow.appendChild(_teamPanelSendBtn);
    chatPane.appendChild(inputRow);
    _teamPanelInputRow = inputRow;
    _applyTeamReadOnly(!!team.ownerless);

    _teamPanelOverlay.appendChild(panel);
    _teamPanelOverlay.classList.add('open');
    document.body.style.overflow = 'hidden';

    _markTeamSeen(team.id);
    _loadTeamInfo(team.id);
    _loadTeamMessages(team.id);
}

function closeTeamPanel() {
    _teamPanelIsCreator = false;
    if (_teamPanelOverlay) {
        _teamPanelOverlay.classList.remove('open');
        document.body.style.overflow = '';
    }
    _teamPanelTeamId = null;
}

// R2.8 Operation: No Dead Ends -- roster, invite code, rotate, leave, and
// remove-member all read from the one route (GET /api/teams/<id>) that
// already returned every field these need; nothing here required a new
// backend read. Loaded separately from the message thread so a slow/failed
// fetch of one never blocks the other.
async function _loadTeamInfo(teamId) {
    _teamPanelInfo.innerHTML = '';
    var loading = document.createElement('p');
    loading.className = 'team-panel-info-loading';
    loading.textContent = 'Loading team info…';
    _teamPanelInfo.appendChild(loading);

    var result = await api('/api/teams/' + teamId);

    // Panel may have been closed or reopened for a different team, or by the
    // next account (null), by now.
    if (!result || _teamPanelTeamId !== teamId) return;

    _teamPanelInfo.innerHTML = '';

    if (result.status !== 200) {
        var err = document.createElement('p');
        err.className = 'error';
        err.textContent = "Couldn't load team info.";
        _teamPanelInfo.appendChild(err);
        return;
    }

    var data = result.data;

    // Fresh counts from this fetch are more current than whatever the team
    // card looked like at the moment "Open" was clicked -- a campfire log
    // added by someone else between then and now would otherwise still
    // show the stale number for the rest of this panel's lifetime.
    if (_teamPanelMeta) {
        _teamPanelMeta.textContent = data.member_count + (data.member_count === 1 ? ' member' : ' members');
    }
    if (_teamPanelStats) {
        // The campfire section below owns stage and log count now, so this
        // line carries the thing you actually opened the panel to find out.
        var movedToday = (data.members || []).filter(function (m) { return m.completed_today; }).length;
        var totalMembers = (data.members || []).length;
        _teamPanelStats.classList.toggle('has-moved', movedToday > 0);
        if (movedToday === 0) {
            _teamPanelStats.textContent = 'No one has logged a mission yet today';
        } else if (movedToday === totalMembers) {
            _teamPanelStats.textContent = totalMembers === 1
                ? '\u2713 You moved today'
                : '\u2713 Everyone moved today';
        } else {
            _teamPanelStats.textContent = '\u2713 ' + movedToday + ' of ' + totalMembers + ' moved today';
        }
    }

    _teamPanelIsCreator = !!data.is_creator;
    _teamPanelMembers = data.members || [];
    _refreshPhotoDeletePermissions();
    _applyTeamReadOnly(!!data.ownerless, data.ownerless_notice);

    if (data.ownerless) {
        // Neutral: says what the team can and can't do, never why it has
        // no owner (that can be a report, which is never disclosed).
        var ownerless = document.createElement('p');
        ownerless.className = 'team-panel-info-section team-ownerless-notice';
        ownerless.setAttribute('role', 'status');
        ownerless.textContent = data.ownerless_notice || TEAM_OWNERLESS_NOTICE;
        _teamPanelInfo.appendChild(ownerless);
    }
    _teamPanelInfo.appendChild(_buildCampfireSection(data));
    var rosterSection = _buildRosterSection(data);
    _teamPanelInfo.appendChild(rosterSection);
    // Block labels need the list, but the roster must not wait for it: a slow
    // or failing /api/blocks should cost a button label, never the roster.
    _loadBlocks().then(function () {
        var fresh = _buildRosterSection(data);
        if (rosterSection.parentNode) rosterSection.replaceWith(fresh);
    });
    // No code for an ownerless team: nobody can join it (owner decision #1).
    if (!data.ownerless && data.invite_code) {
        _teamPanelInfo.appendChild(_buildInviteSection(data));
    }
    if (data.is_creator && data.join_requests_pending) {
        _teamPanelInfo.appendChild(_buildJoinRequestsSection(data));
    }
    if (data.is_creator && _teamOtherMembers(data).length) {
        _teamPanelInfo.appendChild(_buildHandOverSection(data));
    }
    _teamPanelInfo.appendChild(_buildLeaveTeamRow(data));

    // Moments last: it is history, not news. Loaded separately so a slow or
    // failing history never holds up the roster, which is what people open
    // the panel for.
    var momentsSection = _buildMomentsSection();
    _teamPanelInfo.appendChild(momentsSection);
    _loadTeamMoments(teamId, momentsSection);
}


// The campfire is the team's shared object -- the thing that grows because
// everyone kept showing up. It was previously one line of text, which is a
// poor showing for the only thing a team collectively owns. Thresholds come
// from the API (`_campfire_progress`) so they are never duplicated here.
function _buildCampfireSection(data) {
    var wrap = document.createElement('div');
    wrap.className = 'team-panel-info-section team-campfire-section';

    var c = data.campfire || {};
    var total = c.total_team_missions || 0;

    var head = document.createElement('div');
    head.className = 'campfire-head';

    var flame = document.createElement('span');
    flame.className = 'campfire-flame campfire-flame-' +
        String(c.stage || 'Kindling').toLowerCase().replace(/\s+/g, '-');
    flame.setAttribute('aria-hidden', 'true');
    flame.textContent = CAMPFIRE_STAGE_EMOJI[c.stage] || '\u2728';
    head.appendChild(flame);

    var headText = document.createElement('div');
    var stageEl = document.createElement('p');
    stageEl.className = 'campfire-stage';
    stageEl.textContent = c.stage || 'Kindling';
    headText.appendChild(stageEl);

    var logsEl = document.createElement('p');
    logsEl.className = 'campfire-logs';
    logsEl.textContent = total + (total === 1 ? ' log' : ' logs') + ' on the fire';
    headText.appendChild(logsEl);
    head.appendChild(headText);
    wrap.appendChild(head);

    if (c.next_stage) {
        var track = document.createElement('div');
        track.className = 'campfire-track';
        track.setAttribute('role', 'progressbar');
        track.setAttribute('aria-valuemin', '0');
        track.setAttribute('aria-valuemax', '100');
        var pct = Math.round((c.progress_to_next_stage || 0) * 100);
        track.setAttribute('aria-valuenow', String(pct));
        track.setAttribute('aria-label', 'Progress to ' + c.next_stage);

        var fill = document.createElement('div');
        fill.className = 'campfire-fill';
        // Always show a sliver so a brand-new campfire doesn't look broken.
        fill.style.width = Math.max(pct, 2) + '%';
        track.appendChild(fill);
        wrap.appendChild(track);

        var cap = document.createElement('p');
        cap.className = 'campfire-caption';
        cap.textContent = c.logs_to_next_stage + ' more to reach ' + c.next_stage;
        wrap.appendChild(cap);
    } else {
        var top = document.createElement('p');
        top.className = 'campfire-caption';
        top.textContent = "The brightest it gets \u2014 and still burning.";
        wrap.appendChild(top);
    }

    return wrap;
}


function _buildMomentsSection() {
    var wrap = document.createElement('div');
    wrap.className = 'team-panel-info-section team-moments-section';

    var label = document.createElement('p');
    label.className = 'team-panel-section-label';
    label.textContent = 'Team history';
    wrap.appendChild(label);

    var body = document.createElement('div');
    body.className = 'team-moments-body';
    var loading = document.createElement('p');
    loading.className = 'team-moments-empty';
    loading.textContent = 'Looking back through it\u2026';
    body.appendChild(loading);
    wrap.appendChild(body);

    return wrap;
}


// `/api/teams/<id>/moments` has existed, humanised and tested, with no caller
// in the app at all -- the "shipped but unreachable through the UI" failure
// CLAUDE.md's verification standard was written after. This is its first
// consumer.
var TEAM_MOMENT_ICON = {
    team_created:          '\uD83C\uDFD5\uFE0F',
    member_joined:         '\uD83D\uDC4B',
    member_left:           '\uD83D\uDC4B',
    campfire_log_added:    '\uD83E\uDeB5',
    campfire_stage_reached:'\u2B50'
};
var TEAM_MOMENTS_SHOWN = 8;

async function _loadTeamMoments(teamId, section) {
    var body = section.querySelector('.team-moments-body');
    if (!body) return;

    var result = await api('/api/teams/' + teamId + '/moments');
    if (_teamPanelTeamId !== teamId) return;   // panel moved on while we waited
    body.innerHTML = '';

    if (!result || result.status !== 200) {
        var err = document.createElement('p');
        err.className = 'team-moments-empty';
        err.textContent = "Couldn't load the team's history just now.";
        body.appendChild(err);
        return;
    }

    var moments = result.data || [];
    if (!moments.length) {
        var empty = document.createElement('p');
        empty.className = 'team-moments-empty';
        empty.textContent = 'Your history starts here.';
        body.appendChild(empty);
        return;
    }

    // Newest first, and only a recent slice: this is a glance back, not an
    // audit log. The Memory Book is where a full history would belong.
    moments.slice(0, TEAM_MOMENTS_SHOWN).forEach(function (m) {
        var row = document.createElement('div');
        row.className = 'team-moment-row';

        var icon = document.createElement('span');
        icon.className = 'team-moment-icon';
        icon.setAttribute('aria-hidden', 'true');
        icon.textContent = TEAM_MOMENT_ICON[m.moment_type] || '\u2022';
        row.appendChild(icon);

        var textWrap = document.createElement('div');
        var text = document.createElement('p');
        text.className = 'team-moment-text';
        text.textContent = m.display_text;
        textWrap.appendChild(text);

        var when = _momentWhen(m.occurred_at);
        if (when) {
            var whenEl = document.createElement('p');
            whenEl.className = 'team-moment-when';
            whenEl.textContent = when;
            textWrap.appendChild(whenEl);
        }
        row.appendChild(textWrap);
        body.appendChild(row);
    });
}


// Server timestamps are naive UTC. Without the marker the browser reads them as
// LOCAL time, which silently shifts everything by the timezone offset — it made
// "just now" hours wrong, and then made every team look like it had new
// activity forever. One parser, used everywhere, so that can only be fixed or
// broken in one place.
function _parseServerTime(iso) {
    if (!iso) return null;
    var d = new Date(/[Zz]|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : iso + 'Z');
    return isNaN(d.getTime()) ? null : d;
}

function _momentWhen(iso) {
    if (!iso) return '';
    var then = _parseServerTime(iso);
    if (!then) return '';
    var mins = Math.floor((Date.now() - then.getTime()) / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return mins + (mins === 1 ? ' minute ago' : ' minutes ago');
    var hrs = Math.floor(mins / 60);
    if (hrs < 24) return hrs + (hrs === 1 ? ' hour ago' : ' hours ago');
    var days = Math.floor(hrs / 24);
    if (days < 7) return days + (days === 1 ? ' day ago' : ' days ago');
    return then.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

// What a member's row says about today. Deliberately has no "missed it" state:
// someone who hasn't moved yet simply has nothing said about their day, which
// is the difference between witnessing and supervising. Never punish who
// showed up -- and never report on who hasn't.
function _rosterStatusText(m) {
    var parts = [];
    if (m.completed_today) {
        parts.push('\u2713 Moved today');
    } else if (m.completed_today_count > 0) {
        parts.push(m.completed_today_count + ' of 5 today');
    }
    if (m.current_streak > 0) {
        parts.push('\uD83D\uDD25 ' + m.current_streak + (m.current_streak === 1 ? ' day' : ' days'));
    }
    return parts.join('  \u00b7  ');
}


// --- Moderation decisions and appeals ---------------------------------------
//
// Only surfaced to somebody who actually has a decision against them. A
// permanent "Appeals" entry in a movement app's settings reads as an
// accusation to the overwhelming majority of people who will never see one.

async function refreshModerationVisibility() {
    var row = document.getElementById('settings-row-moderation');
    if (!row) return;
    var res = await api('/api/moderation/decisions');
    if (!res) return;                      // for the previous account
    var has = res.status === 200 && Array.isArray(res.data) && res.data.length > 0;
    row.hidden = !has;
}


async function openModerationDecisions() {
    // The panel is in the markup, beside its button. It used to be created
    // here and appended to #settings-menu, which placed it after the Log Out
    // button at the bottom of the menu -- nowhere near the control that
    // opened it, and unreachable in reading order for anyone using the
    // keyboard to get there.
    var host = document.getElementById('moderation-panel');
    if (!host) return;

    var btn = document.getElementById('btn-moderation-decisions');

    // A second press closes it. A control with aria-expanded has to be able
    // to go back to false, or the state it reports becomes a lie.
    if (!host.hidden) {
        host.hidden = true;
        if (btn) btn.setAttribute('aria-expanded', 'false');
        return;
    }
    host.hidden = false;
    if (btn) btn.setAttribute('aria-expanded', 'true');
    host.innerHTML = '';

    var heading = document.createElement('h3');
    heading.className = 'moderation-panel-heading';
    heading.textContent = 'Decisions about your account';
    host.appendChild(heading);

    var decisions = await api('/api/moderation/decisions');
    var appeals = await api('/api/appeals');
    // Keyed by the decision, not the action name: two decisions can share a
    // name, and appealing one of them must not make the other look appealed.
    var byDecision = {};
    if (appeals && appeals.status === 200) {
        (appeals.data || []).forEach(function (a) { byDecision[a.decision_id] = a; });
    }

    if (!decisions || !appeals) return;    // signed out during either request
    if (decisions.status !== 200) {
        // Not "no decisions": there may be one, and it can be appealed.
        var failed = document.createElement('p');
        failed.className = 'moderation-empty';
        failed.textContent = 'That did not load. Try again in a moment.';
        host.appendChild(failed);
        return;
    }
    var rows = decisions.data || [];
    if (!rows.length) {
        var none = document.createElement('p');
        none.className = 'moderation-empty';
        none.textContent = 'Nothing here. No decisions have been made about your account.';
        host.appendChild(none);
        return;
    }

    rows.forEach(function (d) {
        var card = document.createElement('div');
        card.className = 'moderation-decision';

        var what = document.createElement('p');
        what.className = 'moderation-decision-what';
        what.textContent = MODERATION_DECISION_LABELS[d.action] || d.action;
        card.appendChild(what);

        var when = document.createElement('p');
        when.className = 'moderation-decision-when';
        when.textContent = _parseServerTime(d.decided_at).toLocaleDateString();
        card.appendChild(when);

        var existing = byDecision[d.decision_id];
        if (existing) {
            var state = document.createElement('p');
            state.className = 'moderation-decision-state';
            state.textContent = existing.status === 'closed'
                ? ('Appeal ' + existing.outcome + (existing.outcome_note
                    ? ' \u2014 ' + existing.outcome_note : ''))
                : 'Appeal submitted. Someone will look at this.';
            card.appendChild(state);
        } else if (d.appealable) {
            card.appendChild(_buildAppealForm(d, card));
        }
        host.appendChild(card);
    });
}


var MODERATION_DECISION_LABELS = {
    'suspend_social': 'Posting to teams is paused',
    'remove_from_team': 'Removed from a team',
    'restrict_content': 'Something you posted was hidden',
    'restrict_reporting': 'Reporting is paused on your account',
    'restrict_reporter': 'Reporting is paused on your account'
};


function _buildAppealForm(decision, card) {
    var form = document.createElement('div');
    form.className = 'moderation-appeal-form';

    var labelId = 'appeal-reason-' + decision.decision_id;
    var label = document.createElement('label');
    label.className = 'moderation-appeal-label';
    label.setAttribute('for', labelId);
    label.textContent = 'Why should this be looked at again?';
    form.appendChild(label);

    var input = document.createElement('textarea');
    input.id = labelId;
    input.className = 'moderation-appeal-input';
    input.rows = 3;
    input.maxLength = 2000;
    form.appendChild(input);

    var send = document.createElement('button');
    send.type = 'button';
    send.className = 'moderation-appeal-btn';
    send.textContent = 'Appeal this';
    var out = document.createElement('p');
    out.className = 'moderation-decision-state';
    out.setAttribute('role', 'status');
    send.addEventListener('click', async function () {
        send.disabled = true;
        out.textContent = '';
        var res = await api('/api/appeals', 'POST', {
            decision_id: decision.decision_id,
            reason: input.value.trim() || null
        });
        // Says nothing about who reported anything or what happens next.
        out.textContent = (res && res.status === 201)
            ? 'Appeal submitted. Someone will look at this.'
            : (res && res.status === 409)
                ? 'You have already appealed this one.'
                : 'That did not send. Try again in a moment.';
        if (res && (res.status === 201 || res.status === 409)) {
            form.replaceWith(out);
            return;
        }
        send.disabled = false;             // keep what they wrote
    });
    form.appendChild(send);
    form.appendChild(out);
    return form;
}


async function _loadBlocks() {
    var res = await api('/api/blocks');
    if (res && res.status === 200 && Array.isArray(res.data)) {
        blockedUserIds = res.data.map(function (b) { return b.user_id; });
    }
    return blockedUserIds;
}


function _buildRosterSection(data) {
    var wrap = document.createElement('div');
    wrap.className = 'team-panel-info-section';

    var label = document.createElement('p');
    label.className = 'team-panel-section-label';
    label.textContent = 'Members';
    wrap.appendChild(label);

    var roster = document.createElement('div');
    roster.className = 'team-roster';

    data.members.forEach(function (m) {
        var row = document.createElement('div');
        row.className = 'team-roster-row';

        // Name + today's status + streak, and nothing else. This is the
        // witness-only model from Teams v1: enough to see that the people you
        // share a campfire with showed up, never enough to rank them.
        var main = document.createElement('div');
        main.className = 'team-roster-main';

        var name = document.createElement('span');
        name.className = 'team-roster-name';
        // `m.name`, not `m.username`: the server no longer sends other
        // people's logins at all. It sends a display name, or a stable
        // "Member N" for anybody who has not set one.
        //
        // "(You)" is decided HERE, from the id the roster already returns
        // compared against your own /api/me id. It is not a server field and
        // must not become one: which row is "you" is different for every
        // reader of the same roster, so a cached or shared response carrying
        // it would mark the wrong person.
        var isSelf = !!(currentUser && m.user_id === currentUser.id);
        var suffix = '';
        if (isSelf) suffix += ' (You)';
        if (m.is_creator) suffix += ' (Creator)';
        name.textContent = (m.name || 'Member') + suffix;
        if (isSelf) name.classList.add('is-self');
        main.appendChild(name);

        var status = _rosterStatusText(m);
        if (status) {
            var statusEl = document.createElement('span');
            statusEl.className = 'team-roster-status';
            if (m.completed_today) statusEl.classList.add('is-done');
            statusEl.textContent = status;
            main.appendChild(statusEl);
        }

        row.appendChild(main);

        // Creator can remove any other member -- never themselves (Leave
        // Team is that action) and never rendered for anyone but the creator.
        if (data.is_creator && m.user_id !== currentUser.id) {
            var removeBtn = document.createElement('button');
            removeBtn.type = 'button';
            removeBtn.className = 'team-roster-remove-btn';
            removeBtn.textContent = 'Remove';
            removeBtn.addEventListener('click', function () {
                if (removeBtn.dataset.confirming) {
                    _submitRemoveMember(data.id, m.user_id, removeBtn);
                } else {
                    removeBtn.dataset.confirming = '1';
                    removeBtn.textContent = 'Confirm?';
                    removeBtn.classList.add('team-roster-remove-btn-confirm');
                }
            });
            row.appendChild(removeBtn);
        }

        // Block / Unblock, and Report. Offered for everybody except yourself.
        //
        // Blocking is deliberately quiet: no confirmation copy about the other
        // person, no "they will be notified" reassurance, because they are not
        // notified and saying so invites the question.
        if (m.user_id !== currentUser.id) {
            row.appendChild(_buildMemberModerationControls(data, m));
        }

        roster.appendChild(row);
    });

    wrap.appendChild(roster);
    return wrap;
}


function _buildMemberModerationControls(data, member) {
    var box = document.createElement('div');
    box.className = 'team-roster-mod';

    var isBlocked = blockedUserIds.indexOf(member.user_id) !== -1;

    var blockBtn = document.createElement('button');
    blockBtn.type = 'button';
    blockBtn.className = 'team-roster-mod-btn';
    blockBtn.textContent = isBlocked ? 'Unblock' : 'Block';
    blockBtn.setAttribute('aria-label',
        (isBlocked ? 'Unblock ' : 'Block ') + (member.name || 'this member'));
    blockBtn.addEventListener('click', async function () {
        blockBtn.disabled = true;
        var nowBlocked = blockedUserIds.indexOf(member.user_id) === -1;
        var res = await api('/api/blocks/' + member.user_id,
                            nowBlocked ? 'PUT' : 'DELETE');
        if (res && (res.status === 204 || res.status === 200)) {
            if (nowBlocked) {
                blockedUserIds.push(member.user_id);
            } else {
                blockedUserIds = blockedUserIds.filter(function (id) {
                    return id !== member.user_id;
                });
            }
            blockBtn.textContent = nowBlocked ? 'Unblock' : 'Block';
            blockBtn.setAttribute('aria-label',
                (nowBlocked ? 'Unblock ' : 'Block ') + (member.name || 'this member'));
            // The thread changes as soon as a block lands, so reload it.
            if (data && data.id) _loadTeamMessages(data.id);
        }
        blockBtn.disabled = false;
    });
    box.appendChild(blockBtn);

    var reportBtn = document.createElement('button');
    reportBtn.type = 'button';
    reportBtn.className = 'team-roster-mod-btn';
    reportBtn.textContent = 'Report';
    reportBtn.setAttribute('aria-label', 'Report ' + (member.name || 'this member'));
    reportBtn.addEventListener('click', function () {
        _openReportPicker(box, {
            subject_type: 'user',
            reported_user_id: member.user_id,
            team_id: data.id
        }, member.user_id);
    });
    box.appendChild(reportBtn);

    return box;
}


// The categories the server accepts. Kept in the same order and wording as
// REPORT_CATEGORIES in app.py; the server rejects anything else, so a drift
// here is a 400 rather than a silently mis-filed report.
var REPORT_CATEGORY_LABELS = [
    ['harassment', 'Harassment'],
    ['threats', 'Threats'],
    ['inappropriate_content', 'Inappropriate content'],
    ['child_safety', 'Child safety'],
    ['spam', 'Spam'],
    ['other', 'Something else']
];


// "Report and block" (tester round 1, S4): after a report goes through, the
// same picker offers to block the person too. Reporting first keeps the
// evidence; the server also accepts a report after a block now.
function _offerBlockAfterReport(picker, blockUserId) {
    if (!blockUserId || blockedUserIds.indexOf(blockUserId) !== -1) return;
    var blockBtn = document.createElement('button');
    blockBtn.type = 'button';
    blockBtn.className = 'report-picker-btn report-picker-block';
    blockBtn.textContent = 'Block them too';
    blockBtn.addEventListener('click', async function () {
        blockBtn.disabled = true;
        var res = await api('/api/blocks/' + blockUserId, 'PUT');
        if (res && (res.status === 204 || res.status === 200)) {
            if (blockedUserIds.indexOf(blockUserId) === -1) blockedUserIds.push(blockUserId);
            blockBtn.textContent = 'Blocked';
            if (_teamPanelTeamId) {
                _loadTeamMessages(_teamPanelTeamId);
                _loadTeamInfo(_teamPanelTeamId);   // the roster's Block reads Unblock
            }
        } else {
            blockBtn.disabled = false;
            blockBtn.textContent = 'That did not work. Try again.';
        }
    });
    picker.appendChild(blockBtn);
}

function _openReportPicker(anchorEl, payload, blockUserId) {
    var existing = anchorEl.querySelector('.report-picker');
    if (existing) { existing.remove(); return; }

    var picker = document.createElement('div');
    picker.className = 'report-picker';
    picker.setAttribute('role', 'group');
    picker.setAttribute('aria-label', 'Choose a reason for this report');

    var heading = document.createElement('p');
    heading.className = 'report-picker-heading';
    heading.textContent = 'What is wrong?';
    picker.appendChild(heading);

    REPORT_CATEGORY_LABELS.forEach(function (pair) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'report-picker-btn';
        btn.textContent = pair[1];
        btn.addEventListener('click', async function () {
            picker.querySelectorAll('button').forEach(function (b) { b.disabled = true; });
            var body = Object.assign({ category: pair[0] }, payload);
            var res = await api('/api/reports', 'POST', body);
            var done = document.createElement('p');
            done.className = 'report-picker-done';
            // Says nothing about the other person or what will happen to them.
            done.textContent = (res && res.status === 201)
                ? 'Thanks \u2014 someone will look at this.'
                : 'That did not send. Try again in a moment.';
            picker.innerHTML = '';
            picker.appendChild(done);
            if (res && res.status === 201) _offerBlockAfterReport(picker, blockUserId);
        });
        picker.appendChild(btn);
    });

    anchorEl.appendChild(picker);
}

async function _submitRemoveMember(teamId, memberUserId, btn) {
    btn.disabled = true;
    btn.textContent = 'Removing…';

    var result = await api('/api/teams/' + teamId + '/members/' + memberUserId, 'DELETE');

    if (!result || (result.status !== 200 && result.status !== 204)) {
        btn.disabled = false;
        btn.textContent = (result && result.data && result.data.error) || "Couldn't remove — try again.";
        return;
    }

    // Refresh this panel's roster/counts and the outer teams list's
    // member_count in the background -- the panel stays open, only the
    // removed person's row disappears.
    if (_teamPanelTeamId === teamId) _loadTeamInfo(teamId);
    loadTeams();
}

// "Expires on Fri 25 Dec" (tester round 2): the server sends UTC without a
// zone, so the Z is added before the browser shows it in local time.
function _inviteExpiryHint(iso) {
    var when = iso ? new Date(/Z|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + 'Z') : null;
    if (!when || isNaN(when.getTime())) return 'Codes last 7 days. Only you can see this one.';
    var day = when.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
    return 'This code expires on ' + day + '. Codes last 7 days. Only you can see this one.';
}

function _buildInviteSection(data) {
    var wrap = document.createElement('div');
    wrap.className = 'team-panel-info-section';

    var label = document.createElement('p');
    label.className = 'team-panel-section-label';
    label.textContent = 'Invite';
    wrap.appendChild(label);

    var row = document.createElement('div');
    row.className = 'team-panel-invite-row';

    var codeEl = document.createElement('span');
    codeEl.className = 'team-invite-code team-invite-code-inline';
    codeEl.textContent = data.invite_code;
    row.appendChild(codeEl);

    // Codes last 7 days (2026-12-18); an expired one is rotated for a new one.
    var expiry = document.createElement('p');
    expiry.className = 'field-hint team-invite-expiry';
    expiry.textContent = data.invite_expired
        ? 'This code has expired. Rotate it to get a new one.'
        : _inviteExpiryHint(data.invite_expires_at);
    wrap.appendChild(expiry);

    var copyBtn = document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'btn-primary';
    copyBtn.textContent = 'Copy Link';
    copyBtn.addEventListener('click', function () {
        var link = window.location.origin + '/?join=' + codeEl.textContent;
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(link).then(function () {
                copyBtn.textContent = 'Copied!';
                setTimeout(function () { copyBtn.textContent = 'Copy Link'; }, 1500);
            });
        }
    });
    row.appendChild(copyBtn);

    if (data.is_creator) {
        var rotateBtn = document.createElement('button');
        rotateBtn.type = 'button';
        rotateBtn.className = 'retention-btn retention-btn-ghost';
        rotateBtn.textContent = 'Rotate Code';
        rotateBtn.addEventListener('click', async function () {
            rotateBtn.disabled = true;
            var result = await api('/api/teams/' + data.id + '/rotate-invite', 'POST');
            rotateBtn.disabled = false;
            if (!result || result.status !== 200) return;
            codeEl.textContent = result.data.invite_code;
            expiry.textContent = _inviteExpiryHint(result.data.invite_expires_at);
            rotateBtn.textContent = 'Rotated!';
            setTimeout(function () { rotateBtn.textContent = 'Rotate Code'; }, 1500);
        });
        row.appendChild(rotateBtn);
    }

    wrap.appendChild(row);
    return wrap;
}

// Leaving a team is the one irreversible control on this screen, and it was
// the only one without a confirmation.
//
// An independent walkthrough tapped it once and was out of the team within
// 200ms: the panel closed, the Team tab vanished from the nav, and the user
// landed on Progress with nothing said. No confirmation beforehand, no
// acknowledgement afterwards, and no way back except being re-invited. A
// failed leave was silent too — the handler re-enabled the button and
// returned without showing an error.
//
// Meanwhile this codebase already asks twice for strictly LESS destructive
// things: removing a member, deleting a photo, spending acorns. Leaving sat
// directly under the invite row, styled identically to Rotate Code.
//
// Two taps, the same pattern as everywhere else, plus the sentence that
// actually matters: your own streak and history are not affected. That is the
// thing somebody hesitating over this button is afraid of.
function _buildLeaveTeamRow(data) {
    var wrap = document.createElement('div');
    wrap.className = 'team-panel-info-section team-panel-leave-row';

    var note = document.createElement('p');
    note.className = 'team-panel-leave-note';
    note.hidden = true;

    // Owner decision 2026-11-13. The person who created the team cannot just
    // walk away from it: with other people in it they choose who looks after
    // it (the picker below, sent with the leave), and alone in it, leaving
    // deletes it -- so the confirmation says exactly that.
    // Owner decision #1: the picker also offers "nobody" (P3), which leaves
    // the team ownerless and read-only. The last member of an ownerless team
    // gets the same delete confirmation as a sole creator.
    var others = _teamOtherMembers(data);
    var mustPick = !!data.is_creator && others.length > 0;
    var deletesTeam = (!!data.is_creator || !!data.ownerless) && others.length === 0;
    var picker = mustPick ? _buildTeamMemberPicker(data, 'leave', 'Before you leave, hand the team to', true) : null;
    if (picker) picker.wrap.hidden = true;
    var NOBODY_NOTE = 'If you leave it without an owner, nobody can join it, remove '
        + 'anyone or post anything new in it, including photos and challenges. '
        + 'Members can still read it, report a problem and leave. StreakFit '
        + "can't give it a new owner yet, so it may stay like that with no end "
        + 'date. Your streak, XP and acorns stay exactly as they are.';
    if (picker) {
        picker.select.addEventListener('change', function () {
            if (!pending) return;
            if (picker.select.value === 'none') {
                leaveBtn.textContent = 'Tap again to leave without an owner';
                note.textContent = NOBODY_NOTE;
            } else {
                leaveBtn.textContent = 'Tap again to hand over and leave';
                note.textContent = 'You created this team, so choose who looks after '
                    + 'it. Your streak, XP and acorns stay exactly as they are.';
            }
        });
    }

    var pending = false;
    var leaveBtn = document.createElement('button');
    leaveBtn.type = 'button';
    leaveBtn.className = 'retention-btn retention-btn-ghost';
    leaveBtn.textContent = 'Leave Team';
    function reset() {
        pending = false;
        // The next attempt asks from the start. Keeping "Nobody" chosen meant
        // the retry said "hand over" while sending no_owner.
        if (picker) picker.select.value = '';
        leaveBtn.disabled = false;
        leaveBtn.textContent = 'Leave Team';
        leaveBtn.classList.remove('is-confirming');
    }
    leaveBtn.addEventListener('click', async function () {
        if (!pending) {
            pending = true;
            leaveBtn.classList.add('is-confirming');
            note.hidden = false;
            if (mustPick) {
                picker.wrap.hidden = false;
                leaveBtn.textContent = 'Tap again to hand over and leave';
                note.textContent = 'You created this team, so choose who looks after '
                    + 'it. Your streak, XP and acorns stay exactly as they are.';
            } else if (deletesTeam) {
                // Owner decision #6 (2026-11-14), corrected for review D-R5-1:
                // true even when a review or legal hold keeps the team for a
                // while, and shown to everybody, so it reveals no report.
                leaveBtn.textContent = 'Tap again to delete '
                    + (data.name || 'this team') + ' and leave';
                note.textContent = "You're the only one in this team, so leaving "
                    + 'deletes it. All of its chat and photos go, including messages '
                    + 'and photos from people who have already left, and so does its '
                    + 'history. If any of it has to be kept for a safety review or a '
                    + "legal hold, it's kept only until that ends and then deleted. "
                    + "This can't be undone. Your streak, XP and acorns stay.";
            } else {
                leaveBtn.textContent = 'Tap again to leave ' + (data.name || 'this team');
                note.textContent = 'Your streak, XP and acorns stay exactly as they '
                    + 'are. You would need a new invite to come back.';
            }
            return;
        }
        var body;
        if (mustPick) {
            if (!picker.select.value) {
                note.textContent = 'Choose who looks after the team, or nobody, first.';
                picker.select.focus();
                return;
            }
            body = picker.select.value === 'none'
                ? { no_owner: true }
                : { new_owner_user_id: Number(picker.select.value) };
        } else if (deletesTeam) {
            body = { delete_team: true };
        }
        leaveBtn.disabled = true;
        var result = await api('/api/teams/' + data.id + '/leave', 'POST', body);
        if (!result || result.status !== 200) {
            var d = (result && result.data) || {};
            if (d.error === 'new_owner_not_eligible' && picker) {
                // The member picked cannot be handed the team (owner decision
                // #1). Nothing about the team changed, so no reload: a reload
                // rebuilt this row and wiped the reason at once, so the tap
                // looked like it did nothing (round-6 review R6-3). Keep the
                // picker open with the reason under it, so "Nobody" -- or
                // another member -- can be chosen and tapped next.
                leaveBtn.disabled = false;
                picker.wrap.hidden = false;
                note.hidden = false;
                note.textContent = d.message || d.error;
                return;
            }
            reset();
            if (picker) picker.wrap.hidden = true;
            note.hidden = false;
            note.textContent = d.message || d.error
                || 'Could not leave just now — try again in a moment.';
            // The roster changed under us (someone joined or left): reload
            // the panel so the next attempt asks the right question.
            if (d.error === 'owner_must_choose' || d.error === 'team_will_be_deleted'
                    || d.error === 'new_owner_not_a_member') {
                if (_teamPanelTeamId === data.id) _loadTeamInfo(data.id);
            }
            return;
        }
        closeTeamPanel();
        loadTeams();
        // Say it happened. The walkthrough's complaint was not only the
        // missing confirmation but the silence afterwards — the Team tab
        // simply disappeared from the nav.
        showRickieReaction('You left ' + (data.name || 'the team')
            + '. Your streak is untouched.', { plain: true });
    });
    wrap.appendChild(leaveBtn);
    if (picker) wrap.appendChild(picker.wrap);
    wrap.appendChild(note);

    return wrap;
}

// Everybody on the roster except you.
function _teamOtherMembers(data) {
    return (data.members || []).filter(function (m) {
        return !(currentUser && m.user_id === currentUser.id);
    });
}

// A labelled <select> of the other members, for handing the team over.
// Names are the roster's own labels (display name or "Member N"), never logins.
function _buildTeamMemberPicker(data, idSuffix, labelText, withNobody) {
    var wrap = document.createElement('div');
    wrap.className = 'team-handover';
    var id = 'team-handover-' + idSuffix + '-' + data.id;
    var label = document.createElement('label');
    label.setAttribute('for', id);
    label.textContent = labelText;
    var select = document.createElement('select');
    select.id = id;
    var blank = document.createElement('option');
    blank.value = '';
    blank.textContent = 'Choose a member';
    select.appendChild(blank);
    _teamOtherMembers(data).forEach(function (m) {
        var opt = document.createElement('option');
        opt.value = String(m.user_id);
        opt.textContent = m.name || 'Member';
        select.appendChild(opt);
    });
    if (withNobody) {
        var nobody = document.createElement('option');
        nobody.value = 'none';
        nobody.textContent = 'Nobody (leave it without an owner)';
        select.appendChild(nobody);
    }
    wrap.appendChild(label);
    wrap.appendChild(select);
    return { wrap: wrap, select: select };
}

// "Hand over the team": the creator gives the team (and its Remove / Rotate
// Code powers) to another member and stays in it. Two taps, like every other
// action here that cannot be taken back by the person doing it.
var HANDOVER_HELP_TEXT = 'A team can only be handed to a member who has told StreakFit ' +
    'they are an adult and whose account has no restrictions. The new owner gets ' +
    'Remove and Rotate Code, and you stay in the team.';

// People waiting to join a team with a teen in it. The owner only.
function _buildJoinRequestsSection(data) {
    var wrap = document.createElement('div');
    wrap.className = 'team-panel-info-section team-join-requests';
    var label = document.createElement('p');
    label.className = 'team-panel-section-label';
    label.textContent = 'Waiting to join';
    wrap.appendChild(label);
    api('/api/teams/' + data.id + '/join-requests').then(function (res) {
        if (!res || res.status !== 200) return;
        if (!res.data || !res.data.length) { wrap.remove(); return; }
        res.data.forEach(function (r) {
            var row = document.createElement('div');
            row.className = 'team-roster-row team-join-request-row';
            // Who is asking (tester round 2, NS2): username, display name if
            // set, and adult/teen. textContent only: never innerHTML.
            var who = document.createElement('div');
            who.className = 'team-roster-main';
            var name = document.createElement('span');
            name.className = 'team-roster-name';
            name.textContent = r.username || r.name || 'Someone';
            who.appendChild(name);
            var meta = document.createElement('span');
            meta.className = 'team-roster-status';
            var band = r.age_band === 'adult' ? 'Adult (18+)'
                : r.age_band === 'teen' ? 'Teen (13-17)' : 'Age not given';
            meta.textContent = (r.name && r.name !== r.username ? r.name + ' \u00b7 ' : '') + band;
            who.appendChild(meta);
            row.appendChild(who);
            var actions = document.createElement('div');
            actions.className = 'team-join-request-actions';
            row.appendChild(actions);
            ['approve', 'decline'].forEach(function (decision) {
                var b = document.createElement('button');
                b.type = 'button';
                b.className = 'team-roster-mod-btn';
                b.textContent = decision === 'approve' ? 'Let in' : 'Decline';
                b.addEventListener('click', async function () {
                    b.disabled = true;
                    var out = await api('/api/teams/' + data.id + '/join-requests/' + r.request_id,
                                        'POST', { decision: decision });
                    if (out && out.status === 200) {
                        row.remove();
                        // The last request decided: the section goes too
                        // (tester round 3), not an empty "Waiting to join".
                        if (!wrap.querySelector('.team-join-request-row')) wrap.remove();
                        if (decision === 'approve') _loadTeamInfo(data.id);
                    } else {
                        b.disabled = false;
                        b.textContent = (out && out.data && out.data.error) || 'Try again';
                    }
                });
                actions.appendChild(b);
            });
            wrap.appendChild(row);
        });
    });
    return wrap;
}

function _buildHandOverSection(data) {
    var wrap = document.createElement('div');
    wrap.className = 'team-panel-info-section team-panel-handover';

    var title = document.createElement('p');
    title.className = 'team-panel-section-label';
    title.textContent = 'Hand over the team';
    wrap.appendChild(title);

    var picker = _buildTeamMemberPicker(data, 'owner', 'New team creator');
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'retention-btn retention-btn-ghost';
    btn.id = 'team-handover-btn-' + data.id;
    btn.textContent = 'Hand over';
    picker.wrap.appendChild(btn);
    wrap.appendChild(picker.wrap);

    var status = document.createElement('p');
    status.className = 'team-handover-status';
    status.setAttribute('role', 'status');
    // PR #23 round 8: every handover is refused today (owner decision #1,
    // P1 -- no age can be confirmed yet), so say that before the first tap.
    status.textContent = HANDOVER_HELP_TEXT;
    wrap.appendChild(status);

    var pending = false;
    picker.select.addEventListener('change', function () {
        pending = false;
        btn.textContent = 'Hand over';
        btn.classList.remove('is-confirming');
    });
    btn.addEventListener('click', async function () {
        if (!picker.select.value) {
            status.textContent = 'Choose who should look after the team.';
            picker.select.focus();
            return;
        }
        var chosen = picker.select.options[picker.select.selectedIndex].textContent;
        if (!pending) {
            pending = true;
            btn.classList.add('is-confirming');
            btn.textContent = 'Tap again to hand over to ' + chosen;
            return;
        }
        btn.disabled = true;
        var result = await api('/api/teams/' + data.id + '/owner', 'POST',
                               { new_owner_user_id: Number(picker.select.value) });
        btn.disabled = false;
        pending = false;
        btn.classList.remove('is-confirming');
        btn.textContent = 'Hand over';
        if (!result || result.status !== 200) {
            var d = (result && result.data) || {};
            status.textContent = d.message || d.error || "Couldn't hand it over just now.";
            return;
        }
        status.textContent = chosen + ' now looks after the team.';
        if (_teamPanelTeamId === data.id) _loadTeamInfo(data.id);
        loadTeams();
    });
    return wrap;
}

async function _loadTeamMessages(teamId) {
    _teamPanelThread.innerHTML = '';
    var loading = document.createElement('div');
    loading.className = 'state-loading';
    loading.innerHTML = '<div class="spinner"></div><p>Loading messages…</p>';
    _teamPanelThread.appendChild(loading);

    var result = await api('/api/teams/' + teamId + '/messages');

    // The panel may have been closed (or reopened for a different team, or by
    // the next account: null) before this resolved -- don't paint stale
    // messages into it.
    if (!result || _teamPanelTeamId !== teamId) return;

    _teamPanelThread.innerHTML = '';

    if (result.status !== 200) {
        var errWrap = document.createElement('div');
        errWrap.className = 'teams-error-state';
        var errMsg = document.createElement('p');
        errMsg.className = 'error';
        errMsg.textContent = "Couldn't load messages — try again in a moment.";
        var retryBtn = document.createElement('button');
        retryBtn.className = 'btn-primary teams-retry-btn';
        retryBtn.textContent = 'Retry';
        retryBtn.onclick = function () { _loadTeamMessages(teamId); };
        errWrap.appendChild(errMsg);
        errWrap.appendChild(retryBtn);
        _teamPanelThread.appendChild(errWrap);
        return;
    }

    if (result.data.length === 0) {
        var empty = document.createElement('p');
        empty.className = 'team-panel-empty';
        empty.textContent = 'No messages yet — say hi!';
        _teamPanelThread.appendChild(empty);
        return;
    }

    _teamThreadPainted = false;
    result.data.forEach(function (m) { _appendTeamMsg(m); });
    _teamThreadPainted = true;
    _teamPanelThread.scrollTop = _teamPanelThread.scrollHeight;
}

function _appendTeamMsg(m) {
    var isRickie = m.sender_type === 'rickie';
    // Compare IDS. This compared sender_username to the viewer's own
    // username, which only worked because the server was sending logins —
    // the very thing being fixed. Two people who both chose the display name
    // "Sam" would also have seen each other's messages as their own.
    var isSelf = !isRickie && currentUser && m.sender_user_id != null
        && m.sender_user_id === currentUser.id;

    var wrap = document.createElement('div');
    wrap.className = 'team-msg ' + (isRickie ? 'team-msg-rickie' : (isSelf ? 'team-msg-self' : 'team-msg-other'));

    if (isRickie || !isSelf) {
        var sender = document.createElement('p');
        sender.className = 'team-msg-sender';
        sender.textContent = isRickie ? '🦝 Rickie' : (m.sender_username || 'Someone');
        wrap.appendChild(sender);
    }

    // Report this one message. Only somebody else's, and never Rickie's --
    // Rickie's lines are fixed templates, so there is nothing to report and a
    // control there would just teach people the button is decorative.
    if (!isRickie && !isSelf && m.message_id) {
        var modRow = document.createElement('div');
        modRow.className = 'team-msg-mod';
        var reportMsgBtn = document.createElement('button');
        reportMsgBtn.type = 'button';
        reportMsgBtn.className = 'team-msg-report-btn';
        reportMsgBtn.textContent = 'Report';
        reportMsgBtn.setAttribute('aria-label', 'Report this message');
        reportMsgBtn.addEventListener('click', function () {
            _openReportPicker(modRow, {
                subject_type: m.photo ? 'photo' : 'message',
                subject_ref: m.photo ? m.photo.public_id : m.message_id,
                team_id: _teamPanelTeamId
            }, m.sender_user_id);
        });
        modRow.appendChild(reportMsgBtn);
        wrap.appendChild(modRow);
    }

    if (m.challenge) {
        wrap.appendChild(_buildChallengeCard(m.challenge));
    } else if (m.photo) {
        wrap.appendChild(_buildPhotoBubble(m.photo));
    } else {
        var body = document.createElement('p');
        body.className = 'team-msg-body';
        body.textContent = m.body; // textContent — never innerHTML
        wrap.appendChild(body);
    }

    // When it happened. A thread with no times reads as a database list, and
    // "2 minutes ago" is also the cheapest possible signal that the family is
    // actually around right now.
    if (m.created_at) {
        var when = document.createElement('p');
        when.className = 'team-msg-when';
        when.textContent = _momentWhen(m.created_at);
        wrap.appendChild(when);
    }

    _teamPanelThread.appendChild(wrap);
    _teamPanelThread.scrollTop = _teamPanelThread.scrollHeight;
    // New arrivals animate in; the backlog painted on open does not, or opening
    // the panel would look like a slot machine.
    if (_teamThreadPainted) {
        wrap.classList.add('team-msg-enter');
        requestAnimationFrame(function () { wrap.classList.remove('team-msg-enter'); });
    }
    return wrap;
}

function _photoUrl(publicId) {
    // Built here rather than taken from the response's `url`. The server sends
    // one, but a client that follows a server-supplied path would fetch
    // wherever a tampered response pointed it; deriving it from the open team
    // and the photo's own id can only ever address this team's photos.
    return '/api/teams/' + _teamPanelTeamId + '/photos/' + encodeURIComponent(publicId);
}

// Picking a challenge. A short list of presets and, optionally, one person to
// aim it at -- there is deliberately no free-text box, because a typed dare in
// a family app used by children is a safety hole no moderation closes.
async function openChallengePicker(teamId) {
    if (document.querySelector('.tchallenge-picker-overlay')) return;

    var presets = await api('/api/challenge-presets');
    if (!presets || presets.status !== 200) return;

    var overlay = document.createElement('div');
    overlay.className = 'tchallenge-picker-overlay';
    var sheet = document.createElement('div');
    sheet.className = 'tchallenge-picker';

    var head = document.createElement('div');
    head.className = 'photo-composer-head';
    var title = document.createElement('p');
    title.className = 'photo-composer-title';
    title.textContent = 'Challenge your team';
    var close = document.createElement('button');
    close.type = 'button';
    close.className = 'photo-composer-close';
    close.setAttribute('aria-label', 'Cancel');
    close.textContent = '\u2715';
    close.addEventListener('click', function () { overlay.remove(); });
    head.appendChild(title);
    head.appendChild(close);
    sheet.appendChild(head);

    var whoLabel = document.createElement('p');
    whoLabel.className = 'tchallenge-picker-label';
    whoLabel.textContent = 'Who?';
    sheet.appendChild(whoLabel);

    var whoRow = document.createElement('div');
    whoRow.className = 'tchallenge-who-row';
    var target = { id: null };
    var options = [{ id: null, name: 'Everyone' }].concat(
        (_teamPanelMembers || [])
            .filter(function (m) { return !currentUser || m.user_id !== currentUser.id; })
            .map(function (m) { return { id: m.user_id, name: m.name }; })
    );
    options.forEach(function (opt, i) {
        var chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'photo-filter-chip' + (i === 0 ? ' is-active' : '');
        chip.textContent = opt.name;
        chip.addEventListener('click', function () {
            target.id = opt.id;
            [].forEach.call(whoRow.children, function (c) { c.classList.remove('is-active'); });
            chip.classList.add('is-active');
        });
        whoRow.appendChild(chip);
    });
    sheet.appendChild(whoRow);

    var what = document.createElement('p');
    what.className = 'tchallenge-picker-label';
    what.textContent = 'What?';
    sheet.appendChild(what);

    var list = document.createElement('div');
    list.className = 'tchallenge-preset-list';
    presets.data.forEach(function (p) {
        var row = document.createElement('button');
        row.type = 'button';
        row.className = 'tchallenge-preset';
        var e = document.createElement('span');
        e.className = 'tchallenge-emoji';
        e.setAttribute('aria-hidden', 'true');
        e.textContent = p.emoji;
        var txt = document.createElement('span');
        var t = document.createElement('span');
        t.className = 'tchallenge-preset-title';
        t.textContent = p.title;
        var b = document.createElement('span');
        b.className = 'tchallenge-preset-blurb';
        b.textContent = p.blurb;
        txt.appendChild(t);
        txt.appendChild(b);
        row.appendChild(e);
        row.appendChild(txt);
        row.addEventListener('click', function () {
            row.disabled = true;
            _sendChallenge(teamId, p.key, target.id, overlay);
        });
        list.appendChild(row);
    });
    sheet.appendChild(list);

    overlay.appendChild(sheet);
    document.body.appendChild(overlay);
}

async function _sendChallenge(teamId, presetKey, targetUserId, overlay) {
    if (overlay._sending) return;          // a tap on another one while this sends
    overlay._sending = true;
    var old = overlay.querySelector('.tchallenge-send-error');
    if (old) old.remove();
    var body = { preset_key: presetKey };
    if (targetUserId) body.target_user_id = targetUserId;
    var result = await api('/api/teams/' + teamId + '/challenges', 'POST', body);
    overlay._sending = false;
    if (!result || result.status !== 201) {
        if (!result) { overlay.remove(); return; }
        [].forEach.call(overlay.querySelectorAll('.tchallenge-preset'), function (b) { b.disabled = false; });
        var problem = document.createElement('p');
        problem.className = 'team-msg-send-error tchallenge-send-error';
        problem.setAttribute('role', 'alert');
        problem.textContent = (result.data && result.data.message) || 'That did not send. Try again in a moment.';
        (overlay.querySelector('.tchallenge-picker') || overlay).appendChild(problem);
        return;
    }
    overlay.remove();
    var empty = _teamPanelThread && _teamPanelThread.querySelector('.team-panel-empty');
    if (empty) empty.remove();
    if (_teamPanelTeamId === teamId) _appendTeamMsg(result.data);
}


// A challenge in the thread. Movement is the message -- this is the one thing
// a chat app cannot do, because it does not know whether you actually moved.
function _buildChallengeCard(ch) {
    var box = document.createElement('div');
    box.className = 'tchallenge-card' + (ch.completed_by_me ? ' is-done' : '');

    var head = document.createElement('div');
    head.className = 'tchallenge-head';
    var emoji = document.createElement('span');
    emoji.className = 'tchallenge-emoji';
    emoji.setAttribute('aria-hidden', 'true');
    emoji.textContent = ch.emoji;
    head.appendChild(emoji);

    var headText = document.createElement('div');
    var title = document.createElement('p');
    title.className = 'tchallenge-title';
    title.textContent = ch.title;
    headText.appendChild(title);

    var who = document.createElement('p');
    who.className = 'tchallenge-who';
    // A challenge to someone who has since deleted their account keeps saying
    // it was to one person -- not "the team", which is what its cut link
    // would otherwise read as -- and never says who.
    who.textContent = ch.to_former_member
        ? (ch.from_username || 'Someone') + ' challenged a former teammate'
        : ch.for_everyone
        ? (ch.from_username || 'Someone') + ' challenged the team'
        : (ch.from_username || 'Someone') + ' challenged ' + (ch.to_username || 'someone');
    headText.appendChild(who);
    head.appendChild(headText);
    box.appendChild(head);

    if (ch.blurb) {
        var blurb = document.createElement('p');
        blurb.className = 'tchallenge-blurb';
        blurb.textContent = ch.blurb;
        box.appendChild(blurb);
    }

    // Who has done it. Never who hasn't — there is no list of the absent here,
    // the same rule the team roster follows.
    if (ch.completed_by && ch.completed_by.length) {
        var done = document.createElement('p');
        done.className = 'tchallenge-done-by';
        done.textContent = '\u2713 ' + ch.completed_by.join(', ')
            + (ch.completed_by.length === 1 ? ' did it' : ' did it');
        box.appendChild(done);
    }

    if (ch.completed_by_me) {
        var mine = document.createElement('p');
        mine.className = 'tchallenge-done-by is-me';
        mine.textContent = 'You did this one.';
        box.appendChild(mine);
    } else if (ch.open) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn-primary tchallenge-do-btn';
        btn.textContent = 'I did it';
        btn.addEventListener('click', function () { _completeChallenge(ch, btn, box); });
        box.appendChild(btn);
    } else {
        // Expired. Stated as a fact about the challenge, never as something
        // the person failed to do.
        var over = document.createElement('p');
        over.className = 'tchallenge-blurb';
        over.textContent = 'This one has wrapped up.';
        box.appendChild(over);
    }

    return box;
}

async function _completeChallenge(ch, btn, box) {
    var teamId = _teamPanelTeamId;
    if (!teamId) return;
    btn.disabled = true;
    btn.textContent = 'Nice…';

    var path = '/api/teams/' + teamId + '/challenges/' + encodeURIComponent(ch.public_id) + '/complete';
    var result = await api(path, 'POST');
    if (result && result.status === 409 && result.data && result.data.error === 'challenge_closed') {
        // It wrapped up while this card was on screen. Say so the way an
        // expired card already does -- a fact about the challenge, never
        // something the person failed to do -- instead of resetting the
        // button for another tap that cannot work.
        btn.remove();
        var over = document.createElement('p');
        over.className = 'tchallenge-blurb';
        over.textContent = 'This one has wrapped up.';
        box.appendChild(over);
        return;
    }
    if (!result || result.status !== 200) {
        btn.disabled = false;
        btn.textContent = 'I did it';
        return;
    }

    var data = result.data;
    var summary = _summarizeProgress(data);
    summary.confetti = true;
    summary.celebrate = true;
    if (_rickieAllowsReaction(true)) {
        showRickieReaction(_pickRickieLine('challengeDone'), summary);
    }
    _announceMilestones(data.milestones_unlocked);
    _announceFilters(data.filters_unlocked);

    btn.remove();
    box.classList.add('is-done');
    var mine = document.createElement('p');
    mine.className = 'tchallenge-done-by is-me';
    mine.textContent = 'You did this one.';
    box.appendChild(mine);

    // The natural next beat: you did the thing, now show them. Offered, never
    // required -- it sits there until tapped or ignored.
    if (data.suggest_photo) {
        var prove = document.createElement('button');
        prove.type = 'button';
        prove.className = 'tchallenge-prove-btn';
        prove.textContent = '\uD83D\uDCF8 Prove it — send a victory picture';
        prove.addEventListener('click', function () {
            _challengePhotoFilter = data.suggested_filter || null;
            var input = document.querySelector('.team-panel-input-row input[type=file]');
            if (input) input.click();
        });
        box.appendChild(prove);
    }
    if (currentUser) loadUserPreferences();
}

function _buildPhotoBubble(photo) {
    var box = document.createElement('div');
    box.className = 'team-photo';

    if (photo.removed) {
        var removed = document.createElement('p');
        removed.className = 'team-photo-gone';
        removed.textContent = 'Photo removed';
        box.appendChild(removed);
        return box;
    }
    if (!photo.available) {
        var expired = document.createElement('p');
        expired.className = 'team-photo-gone';
        expired.textContent = 'This photo has expired';
        box.appendChild(expired);
        return box;
    }

    var frame = document.createElement('div');
    frame.className = 'team-photo-frame';
    if (photo.width && photo.height) {
        // Reserve the space before the bytes arrive so the thread doesn't jump.
        frame.style.aspectRatio = photo.width + ' / ' + photo.height;
    }
    var img = document.createElement('img');
    img.className = 'team-photo-img';
    img.alt = photo.caption || 'A photo shared with your team';
    // No loading="lazy" here: the bytes are fetched by _loadAuthedImage and
    // handed over as a blob that is already in memory, so deferring the decode
    // buys nothing -- and inside the hidden Photos tab it left an <img> with a
    // src that never painted.
    frame.appendChild(img);
    box.appendChild(frame);

    // The photo URL is not a public link: it needs the Authorization header, so
    // it is fetched and handed to the page as a blob. That is the whole reason
    // there is no signed-URL or token-in-query path -- a leaked URL is useless.
    _loadAuthedImage(_photoUrl(photo.public_id), img, frame);

    if (photo.caption) {
        var cap = document.createElement('p');
        cap.className = 'team-photo-caption';
        cap.textContent = photo.caption;
        box.appendChild(cap);
    }

    // Kept on the node so permissions can be re-applied later: the thread and
    // the team info load concurrently, and until the info lands we do not yet
    // know whether this viewer is the team's creator.
    box._photo = photo;
    _applyPhotoDeletePermission(box);

    return box;
}

function _mayDeletePhoto(photo) {
    return !!(currentUser && (photo.sender_user_id === currentUser.id || _teamPanelIsCreator));
}

function _applyPhotoDeletePermission(box) {
    var photo = box._photo;
    if (!photo || photo.removed || !photo.available) return;

    var existing = box.querySelector('.team-photo-delete');
    if (!_mayDeletePhoto(photo)) {
        if (existing) existing.remove();
        return;
    }
    if (existing) return;

    var del = document.createElement('button');
    del.type = 'button';
    del.className = 'team-photo-delete';
    del.textContent = 'Delete';
    // Two taps, never a window.confirm: a modal dialog freezes the PWA.
    del.addEventListener('click', function () {
        if (del.dataset.confirming) {
            _deleteTeamPhoto(photo, box);
            return;
        }
        del.dataset.confirming = '1';
        del.textContent = 'Really delete?';
        setTimeout(function () {
            delete del.dataset.confirming;
            del.textContent = 'Delete';
        }, 4000);
    });
    box.appendChild(del);
}

// Called once the team info arrives, because the creator's right to remove any
// photo is only known then -- and a photo bubble rendered before that would
// otherwise never grow its Delete control.
function _refreshPhotoDeletePermissions() {
    if (!_teamPanelThread) return;
    var boxes = _teamPanelThread.querySelectorAll('.team-photo');
    for (var i = 0; i < boxes.length; i++) _applyPhotoDeletePermission(boxes[i]);
}

async function _loadAuthedImage(url, img, frame) {
    var token = localStorage.getItem('streakfit_token');
    try {
        var resp = await fetch(url, { headers: { 'Authorization': 'Bearer ' + token } });
        if (!resp.ok) throw new Error(String(resp.status));
        var blob = await resp.blob();
        var objectUrl = URL.createObjectURL(blob);
        img.src = objectUrl;
        // Released once painted: a long thread of blobs would otherwise pin
        // every photo in memory for the life of the session.
        img.addEventListener('load', function () { URL.revokeObjectURL(objectUrl); }, { once: true });
    } catch (e) {
        frame.classList.add('is-failed');
        var msg = document.createElement('p');
        msg.className = 'team-photo-gone';
        msg.textContent = "Couldn't load this photo";
        frame.appendChild(msg);
    }
}

async function _deleteTeamPhoto(photo, box) {
    var result = await api(_photoUrl(photo.public_id), 'DELETE');
    if (!result || result.status !== 200) return;
    box.innerHTML = '';
    var gone = document.createElement('p');
    gone.className = 'team-photo-gone';
    gone.textContent = 'Photo removed';
    box.appendChild(gone);
}

function _submitTeamMessage() {
    var msg = _teamPanelInput.value.trim();
    if (!msg) return;
    _teamPanelInput.value = '';
    _sendTeamMessage(msg);
}

async function _sendTeamMessage(body) {
    var teamId = _teamPanelTeamId;
    if (!teamId) return;

    _teamPanelSendBtn.disabled = true;

    // Show it straight away, dimmed, rather than freezing the input until the
    // server answers. On a phone on bad signal that wait is the difference
    // between "alive" and "broken".
    var empty0 = _teamPanelThread.querySelector('.team-panel-empty');
    if (empty0) empty0.remove();
    var pending = _appendTeamMsg({
        sender_type: 'user',
        // The optimistic echo must match what the server will send back, or
        // the message jumps sides when the thread reloads.
        sender_user_id: currentUser ? currentUser.id : null,
        sender_username: currentUser
            ? (currentUser.rickie_calls_you || currentUser.display_name || 'You')
            : null,
        body: body,
        created_at: new Date().toISOString(),
    });
    if (pending) pending.classList.add('is-sending');

    var result = await api('/api/teams/' + teamId + '/messages', 'POST', { body: body });
    // The account changed meanwhile, so the box and button may be the next
    // person's by now, in the same team.
    if (!result) return;

    _teamPanelSendBtn.disabled = false;

    if (_teamPanelTeamId !== teamId) return; // panel closed/switched while sending

    if (pending) pending.remove();

    if (result.status !== 201) {
        var errEl = document.createElement('p');
        errEl.className = 'team-msg-send-error';
        errEl.textContent = "Couldn't send — try again.";
        if (!_teamPanelInput.value) _teamPanelInput.value = body;
        _teamPanelThread.appendChild(errEl);
        _teamPanelThread.scrollTop = _teamPanelThread.scrollHeight;
        return;
    }

    var empty = _teamPanelThread.querySelector('.team-panel-empty');
    if (empty) empty.remove();

    _appendTeamMsg(result.data);
    _teamPanelInput.focus();
}

// ── Your data: seeing it, and taking it back ──────────────────────────────────

async function handleExportData() {
    var btn = document.getElementById('btn-export-data');
    if (btn) { btn.disabled = true; btn.textContent = 'Gathering…'; }

    var result = await api('/api/me/data');
    if (btn) { btn.disabled = false; btn.textContent = 'Download my data'; }
    if (!result) return;                   // for the previous account
    if (result.status !== 200) {
        if (btn) btn.textContent = "Couldn't get it";
        return;
    }

    var blob = new Blob([JSON.stringify(result.data, null, 2)], { type: 'application/json' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = 'streakfit-my-data.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    if (btn) btn.textContent = 'Downloaded ✓';
    setTimeout(function () { if (btn) btn.textContent = 'Download my data'; }, 2500);
}

// Deleting an account is the one action with no undo, so it gets a real screen
// rather than a confirm() -- which would also freeze the PWA. The password is
// asked for again because a token left on a shared family tablet must not be
// able to destroy an account.
function openDeleteAccount() {
    if (document.querySelector('.danger-overlay')) return;
    toggleSettings(false);

    var overlay = document.createElement('div');
    overlay.className = 'danger-overlay';

    var sheet = document.createElement('div');
    sheet.className = 'danger-sheet';

    var h = document.createElement('h2');
    h.className = 'danger-title';
    h.textContent = 'Delete your account?';
    sheet.appendChild(h);

    var body = document.createElement('p');
    body.className = 'danger-body';
    body.textContent = 'This removes your streak, your progress, your Memory Book, '
        + 'anything Rickie remembers, and any photos you have shared with a team. '
        + 'It cannot be undone.';
    sheet.appendChild(body);

    var keepNote = document.createElement('p');
    keepNote.className = 'danger-note';
    keepNote.textContent = 'Messages you sent to a team, and team history (joined, '
        + 'challenges, "a photo was shared"), stay in that team without your name on '
        + 'them, with no time limit.';
    sheet.appendChild(keepNote);

    // Owner decision 2026-11-13: say what happens to a team you created
    // BEFORE the button, not only in the refusal after it.
    var teamNote = document.createElement('p');
    teamNote.className = 'danger-note';
    teamNote.textContent = 'A team only you are in is deleted too. If any of it has to '
        + "be kept for a safety review or a legal hold, it's kept only until that ends "
        + 'and then deleted. If you created a team other people are in, open it and use '
        + 'Leave Team first: choose who looks after it, or leave it without an owner.';
    sheet.appendChild(teamNote);

    var pw = document.createElement('input');
    pw.type = 'password';
    pw.className = 'danger-input';
    pw.placeholder = 'Your password';
    pw.setAttribute('autocomplete', 'current-password');
    sheet.appendChild(pw);

    var err = document.createElement('p');
    err.className = 'danger-error';
    err.setAttribute('role', 'alert');
    sheet.appendChild(err);

    var row = document.createElement('div');
    row.className = 'danger-actions';

    var cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'btn-primary danger-cancel';
    cancel.textContent = 'Keep my account';
    cancel.addEventListener('click', function () { overlay.remove(); });

    var go = document.createElement('button');
    go.type = 'button';
    go.className = 'danger-confirm';
    go.textContent = 'Delete everything';
    go.addEventListener('click', async function () {
        err.textContent = '';
        if (!pw.value) { err.textContent = 'Enter your password to confirm.'; return; }
        go.disabled = true;
        cancel.disabled = true;            // too late to keep it: do not say otherwise
        go.textContent = 'Deleting…';

        var result = await api('/api/me', 'DELETE', { password: pw.value });
        go.disabled = false;
        cancel.disabled = false;
        go.textContent = 'Delete everything';

        if (result && result.status === 200) {
            overlay.remove();
            localStorage.removeItem('streakfit_token');
            window.location.reload();
            return;
        }
        var data = (result && result.data) || {};
        err.textContent = data.message
            || (result && result.status === 403 ? "That password doesn't match." : null)
            || "Couldn't delete the account just now.";
    });

    // Cancel first, and styled as the primary button: the safe choice should be
    // the easy one to hit.
    row.appendChild(cancel);
    row.appendChild(go);
    sheet.appendChild(row);
    overlay.appendChild(sheet);
    document.body.appendChild(overlay);
    pw.focus();
}


// ── StreakFit photo filters ────────────────────────────────────────────────────
//
// Composition happens here, in the browser, for three reasons: the server never
// pays to process an image, the upload is one small finished JPEG instead of a
// full-resolution original, and drawing through a canvas drops EXIF as a side
// effect (the server strips it again anyway -- a client is not a safety layer).
//
// The catalog, including each filter's render spec, comes from the server. This
// file implements PRIMITIVES, not filters: adding "Rickie in a party hat" is a
// dict in app.py, and only a genuinely new kind of effect needs code here.

var PHOTO_MAX_EDGE = 1080;      // plenty for a phone screen, ~200 KB as JPEG
var PHOTO_JPEG_QUALITY = 0.82;

var _photoFilters = [];         // as served, including lock state
var _photoAcorns = 0;
var _composerFilterKey = 'none';
var _composerImage = null;
var _composerOverlay = null;
var _overlayImageCache = {};

function _loadOverlayImage(src) {
    if (_overlayImageCache[src]) return _overlayImageCache[src];
    var p = new Promise(function (resolve) {
        var img = new Image();
        // Same-origin SVGs, so the canvas stays untainted and toBlob works.
        img.onload = function () { resolve(img); };
        img.onerror = function () { resolve(null); };   // a missing overlay must not break the photo
        img.src = src;
    });
    _overlayImageCache[src] = p;
    return p;
}

function _anchorPosition(anchor, cw, ch, w, h) {
    var pad = Math.round(cw * 0.03);
    var x = pad, y = pad;
    if (anchor.indexOf('right') !== -1) x = cw - w - pad;
    if (anchor.indexOf('bottom') !== -1) y = ch - h - pad;
    if (anchor.indexOf('center') !== -1) { x = (cw - w) / 2; y = (ch - h) / 2; }
    return { x: x, y: y };
}

// Deterministic scatter: the same photo and filter always land the glyphs in
// the same places, so a preview is honest about what gets sent. Nothing in
// StreakFit should be a surprise draw.
function _scatterSeed(i, salt) {
    var x = Math.sin((i + 1) * 12.9898 + salt * 78.233) * 43758.5453;
    return x - Math.floor(x);
}

async function renderPhotoToCanvas(canvas, img, spec) {
    spec = spec || {};
    var scale = Math.min(1, PHOTO_MAX_EDGE / Math.max(img.naturalWidth, img.naturalHeight));
    var w = Math.max(1, Math.round(img.naturalWidth * scale));
    var h = Math.max(1, Math.round(img.naturalHeight * scale));
    canvas.width = w;
    canvas.height = h;

    var ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, w, h);

    ctx.save();
    if (spec.tint) ctx.filter = spec.tint;
    ctx.drawImage(img, 0, 0, w, h);
    ctx.restore();

    // Glow: a blurred copy of the photo screened over itself -- a soft bloom.
    // Where canvas `filter` is unsupported the copy cannot be blurred, so a
    // plain light screen stands in rather than a sharp double image.
    if (spec.glow) {
        var gr = Math.max(2, Math.round(Math.min(w, h) * (spec.glow.blur || 0.025)));
        ctx.save();
        ctx.globalCompositeOperation = 'screen';
        ctx.globalAlpha = spec.glow.alpha === undefined ? 0.45 : spec.glow.alpha;
        if (_canvasFilterWorks(ctx)) {
            ctx.filter = 'blur(' + gr + 'px)' + (spec.tint ? ' ' + spec.tint : '');
            ctx.drawImage(img, 0, 0, w, h);
        } else {
            ctx.globalAlpha *= 0.35;
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(0, 0, w, h);
        }
        ctx.restore();
    }

    // Mono: the 'saturation' blend takes every pixel's saturation from a grey
    // fill, so Black & White is truly black and white on every browser --
    // including ones that ignore `tint` (canvas `filter`).
    if (spec.mono) {
        ctx.save();
        ctx.globalCompositeOperation = 'saturation';
        ctx.fillStyle = '#808080';
        ctx.fillRect(0, 0, w, h);
        ctx.restore();
    }

    // Wash: one flat colour over the whole photo with a blend mode (warm
    // lifted shadows for Vintage, a cool haze for Winter).
    if (spec.wash) {
        ctx.save();
        ctx.globalCompositeOperation = spec.wash.mode || 'soft-light';
        ctx.globalAlpha = spec.wash.alpha === undefined ? 0.2 : spec.wash.alpha;
        ctx.fillStyle = spec.wash.color || '#ffffff';
        ctx.fillRect(0, 0, w, h);
        ctx.restore();
    }

    if (spec.confetti) {
        var c = spec.confetti;
        var size = Math.round(Math.min(w, h) * (c.size || 0.07));
        ctx.save();
        ctx.font = size + 'px serif';
        ctx.textBaseline = 'middle';
        ctx.textAlign = 'center';
        for (var i = 0; i < (c.count || 12); i++) {
            var gx = _scatterSeed(i, 1) * w;
            var gy = _scatterSeed(i, 2) * h;
            ctx.save();
            ctx.translate(gx, gy);
            ctx.rotate((_scatterSeed(i, 3) - 0.5) * 0.9);
            ctx.globalAlpha = 0.75 + _scatterSeed(i, 4) * 0.25;
            ctx.fillText(c.glyph, 0, 0);
            ctx.restore();
        }
        ctx.restore();
    }

    if (spec.overlays) {
        for (var j = 0; j < spec.overlays.length; j++) {
            var o = spec.overlays[j];
            var oimg = await _loadOverlayImage(o.src);
            if (!oimg) continue;
            var ow = Math.round(Math.min(w, h) * (o.scale || 0.3));
            var oh = Math.round(ow * (oimg.naturalHeight / oimg.naturalWidth || 1));
            var pos = _anchorPosition(o.anchor || 'bottom-right', w, h, ow, oh);
            // `bleed` pushes an overlay past the edge so it reads as leaning
            // into the shot rather than sitting politely inside it.
            if (o.bleed) {
                var bx = ow * o.bleed, by = oh * o.bleed;
                if ((o.anchor || '').indexOf('right') !== -1) pos.x += bx;
                if ((o.anchor || '').indexOf('left') !== -1) pos.x -= bx;
                if ((o.anchor || '').indexOf('bottom') !== -1) pos.y += by;
                if ((o.anchor || '').indexOf('top') !== -1) pos.y -= by;
            }
            ctx.save();
            ctx.globalAlpha = o.opacity === undefined ? 1 : o.opacity;
            ctx.translate(pos.x + ow / 2, pos.y + oh / 2);
            ctx.rotate(((o.rotate || 0) * Math.PI) / 180);
            ctx.drawImage(oimg, -ow / 2, -oh / 2, ow, oh);
            ctx.restore();
        }
    }

    // Vignette: darkened corners. Cheap, and it makes almost any phone photo
    // look composed rather than snapped.
    if (spec.vignette) {
        var vr = Math.max(w, h) * 0.75;
        var vg = ctx.createRadialGradient(w / 2, h / 2, vr * 0.35, w / 2, h / 2, vr);
        vg.addColorStop(0, 'rgba(0,0,0,0)');
        vg.addColorStop(1, 'rgba(0,0,0,' + (spec.vignette.strength || 0.45) + ')');
        ctx.save();
        ctx.fillStyle = vg;
        ctx.fillRect(0, 0, w, h);
        ctx.restore();
    }

    // Burst: rays from behind the subject. This is what a victory looks like
    // when you cannot afford an animation.
    if (spec.burst) {
        var rays = spec.burst.rays || 16;
        var cx = w / 2, cy = h * (spec.burst.cy || 0.42);
        var reach = Math.max(w, h);
        ctx.save();
        ctx.globalCompositeOperation = 'overlay';
        ctx.globalAlpha = spec.burst.alpha === undefined ? 0.5 : spec.burst.alpha;
        for (var b = 0; b < rays; b++) {
            var a0 = (b / rays) * Math.PI * 2;
            var a1 = a0 + (Math.PI * 2 / rays) * 0.45;
            ctx.beginPath();
            ctx.moveTo(cx, cy);
            ctx.arc(cx, cy, reach, a0, a1);
            ctx.closePath();
            ctx.fillStyle = b % 2 ? (spec.burst.to || '#fde68a') : (spec.burst.from || '#fbbf24');
            ctx.fill();
        }
        ctx.restore();
    }

    if (spec.frame) {
        var fw = Math.max(3, Math.round(Math.min(w, h) * (spec.frame.width || 0.03)));
        var grad = ctx.createLinearGradient(0, 0, w, h);
        grad.addColorStop(0, spec.frame.from || '#f59e0b');
        grad.addColorStop(1, spec.frame.to || '#ef4444');
        ctx.save();
        ctx.strokeStyle = grad;
        ctx.lineWidth = fw;
        ctx.strokeRect(fw / 2, fw / 2, w - fw, h - fw);
        ctx.restore();
    }

    // The real number, burned into the picture. A generic camera app cannot
    // print your actual streak on a photo, because it does not know it. This is
    // the one filter primitive that only StreakFit can have, so it reads the
    // live values rather than any decoration the client made up.
    if (spec.stat) {
        var facts = _photoStatFacts(spec.stat.show || ['streak']);
        if (facts.length) {
            var padX = Math.round(w * 0.045);
            var chipH = Math.round(h * 0.085);
            var y = spec.stat.position === 'top' ? padX : h - chipH - padX;
            ctx.save();
            ctx.font = '800 ' + Math.round(chipH * 0.46) + 'px system-ui, sans-serif';
            ctx.textBaseline = 'middle';
            var x = padX;
            facts.forEach(function (f) {
                var tw = ctx.measureText(f).width + chipH * 0.8;
                ctx.globalAlpha = 0.88;
                ctx.fillStyle = spec.stat.dark ? 'rgba(17,24,39,.82)' : 'rgba(255,255,255,.92)';
                _roundRect(ctx, x, y, tw, chipH, chipH / 2);
                ctx.fill();
                ctx.globalAlpha = 1;
                ctx.fillStyle = spec.stat.dark ? '#fff' : '#111827';
                ctx.textAlign = 'left';
                ctx.fillText(f, x + chipH * 0.4, y + chipH / 2);
                x += tw + padX * 0.5;
            });
            ctx.restore();
        }
    }

    if (spec.ribbon) {
        var r = spec.ribbon;
        var bandH = Math.round(h * 0.11);
        var bandY = r.position === 'top' ? 0 : h - bandH;
        var rg = ctx.createLinearGradient(0, bandY, w, bandY + bandH);
        rg.addColorStop(0, r.from || '#4338ca');
        rg.addColorStop(1, r.to || '#7c3aed');
        ctx.save();
        ctx.globalAlpha = 0.92;
        ctx.fillStyle = rg;
        ctx.fillRect(0, bandY, w, bandH);
        ctx.globalAlpha = 1;
        ctx.fillStyle = '#fff';
        ctx.font = '700 ' + Math.round(bandH * 0.46) + 'px system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.letterSpacing = '2px';
        // maxWidth: a long banner on a tall, narrow photo squeezes, never clips.
        ctx.fillText(r.text || '', w / 2, bandY + bandH / 2, w * 0.92);
        ctx.restore();
    }

    return canvas;
}

var _canvasFilterSupport = null;
function _canvasFilterWorks(ctx) {
    if (_canvasFilterSupport === null) {
        var prev = ctx.filter;
        try { ctx.filter = 'blur(1px)'; } catch (e) { /* unsupported */ }
        _canvasFilterSupport = ctx.filter === 'blur(1px)';
        if (_canvasFilterSupport) ctx.filter = prev;
    }
    return _canvasFilterSupport;
}

function _roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
}

// Live values, never invented ones -- a badge claiming a streak the person does
// not have would be the one dishonest thing in the product.
function _photoStatFacts(show) {
    if (!currentUser) return [];
    var out = [];
    show.forEach(function (kind) {
        if (kind === 'streak' && currentUser.current_streak > 0) {
            out.push('\uD83D\uDD25 Day ' + currentUser.current_streak);
        } else if (kind === 'level') {
            out.push('\u2B50 Level ' + currentUser.level + ' \u00b7 ' + currentUser.level_title);
        } else if (kind === 'missions' && currentUser.total_missions > 0) {
            out.push('\u2713 ' + currentUser.total_missions + ' missions');
        } else if (kind === 'acorns' && currentUser.acorns_total > 0) {
            out.push('\uD83C\uDF30 ' + currentUser.acorns_total);
        }
    });
    return out;
}

function _specForKey(key) {
    var f = _photoFilters.find(function (x) { return x.key === key; });
    return f ? f.render : {};
}

async function _refreshPhotoFilters() {
    var result = await api('/api/photo-filters');
    if (result && result.status === 200) {
        _photoFilters = result.data.filters || [];
        _photoAcorns = result.data.acorns_available || 0;
    }
    return _photoFilters;
}


// ── The composer: take a photo -> preview -> filter -> caption -> send ────────

// Solo picture-making: no team required, nothing uploaded. The camera opens
// directly on a phone, same as the team one.
function startSoloPicture() {
    var input = document.getElementById('solo-photo-input');
    if (!input) return;
    if (!input.dataset.wired) {
        input.dataset.wired = '1';
        input.addEventListener('change', function () {
            var file = input.files && input.files[0];
            input.value = '';
            if (file) openPhotoComposer(file, { solo: true });
        });
    }
    input.click();
}


async function openPhotoComposer(file, opts) {
    opts = opts || {};
    // Solo mode. Filters are earned by moving, and until now the only place to
    // USE one was a team photo composer -- so a person with no team could earn
    // the best rewards in the product and never see them. Solo composes the same
    // picture and saves it to the phone.
    var solo = !!opts.solo;
    var teamId = solo ? null : _teamPanelTeamId;
    if (!solo && !teamId) return;

    var img = new Image();
    var objectUrl = URL.createObjectURL(file);
    var loaded = await new Promise(function (resolve) {
        img.onload = function () { resolve(true); };
        img.onerror = function () { resolve(false); };
        img.src = objectUrl;
    });
    if (!loaded) {
        URL.revokeObjectURL(objectUrl);
        alertlessPhotoError(_rickieOff()
            ? "That file didn't look like a photo that can be used."
            : "That file didn't look like a photo Rickie can use.");
        return;
    }
    _composerImage = img;
    _composerFilterKey = 'none';
    if (_challengePhotoFilter) {
        _composerFilterKey = _challengePhotoFilter;
        _challengePhotoFilter = null;
    }

    await _refreshPhotoFilters();
    // A suggested filter the picker does not offer (Rickie Off leaves out the
    // filters that are only his picture) falls back to no filter rather than
    // being sent unseen.
    if (!_photoFilters.some(function (f) { return f.key === _composerFilterKey; })) {
        _composerFilterKey = 'none';
    }
    _buildPhotoComposer(teamId, objectUrl, solo);
}

// Deliberately not window.alert: a modal dialog would freeze the PWA and is a
// jarring way to tell a child their photo didn't work.
function alertlessPhotoError(message) {
    if (!_teamPanelThread) return;
    var el = document.createElement('p');
    el.className = 'team-msg-send-error';
    el.textContent = message;
    _teamPanelThread.appendChild(el);
    _teamPanelThread.scrollTop = _teamPanelThread.scrollHeight;
}

function _buildPhotoComposer(teamId, objectUrl, solo) {
    // Drop a previous sheet without going through _closePhotoComposer(), which
    // also clears _composerImage -- the image this one is about to draw.
    if (_composerOverlay) {
        _composerOverlay.remove();
        _composerOverlay = null;
    }

    var overlay = document.createElement('div');
    overlay.className = 'photo-composer-overlay';
    _composerOverlay = overlay;

    var sheet = document.createElement('div');
    sheet.className = 'photo-composer';

    var head = document.createElement('div');
    head.className = 'photo-composer-head';
    var title = document.createElement('p');
    title.className = 'photo-composer-title';
    title.textContent = solo ? 'Make a picture' : 'Share with your team';
    var closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'photo-composer-close';
    closeBtn.setAttribute('aria-label', 'Cancel');
    closeBtn.textContent = '✕';
    closeBtn.addEventListener('click', _closePhotoComposer);
    head.appendChild(title);
    head.appendChild(closeBtn);
    sheet.appendChild(head);

    var canvas = document.createElement('canvas');
    canvas.className = 'photo-composer-canvas';
    sheet.appendChild(canvas);

    var strip = document.createElement('div');
    strip.className = 'photo-filter-strip';
    sheet.appendChild(strip);

    var note = document.createElement('p');
    note.className = 'photo-filter-note';
    sheet.appendChild(note);

    var captionRow = document.createElement('div');
    captionRow.className = 'photo-caption-row';
    var caption = document.createElement('input');
    caption.type = 'text';
    caption.className = 'photo-caption-input';
    caption.placeholder = 'Say something (optional)';
    caption.maxLength = 140;
    if (!solo) {
        captionRow.appendChild(caption);
        sheet.appendChild(captionRow);
    }

    var privacy = document.createElement('p');
    privacy.className = 'photo-privacy-note';
    // Honest, not reassuring-sounding: the one promise never made here is that
    // a photo cannot be screenshotted, because it can.
    privacy.textContent = solo
        ? 'This stays on your phone. Nothing is uploaded and nobody else sees it.'
        : ('Only your team can open this. It disappears from the '
           + 'app after 30 days, and you can delete it sooner — but anyone who can '
           + 'see it can screenshot it.');
    sheet.appendChild(privacy);

    var actions = document.createElement('div');
    actions.className = 'photo-composer-actions';
    var sendBtn = document.createElement('button');
    sendBtn.type = 'button';
    sendBtn.className = 'btn-primary photo-send-btn';
    sendBtn.textContent = solo ? 'Save to my phone' : 'Send to team';
    actions.appendChild(sendBtn);
    sheet.appendChild(actions);

    overlay.appendChild(sheet);
    document.body.appendChild(overlay);
    document.body.style.overflow = 'hidden';

    function repaint() {
        renderPhotoToCanvas(canvas, _composerImage, _specForKey(_composerFilterKey));
    }

    function paintStrip() {
        strip.innerHTML = '';
        _photoFilters.forEach(function (f) {
            var chip = document.createElement('button');
            chip.type = 'button';
            chip.className = 'photo-filter-chip'
                + (f.key === _composerFilterKey ? ' is-active' : '')
                + (f.unlocked ? '' : ' is-locked');
            chip.setAttribute('aria-pressed', String(f.key === _composerFilterKey));

            var label = document.createElement('span');
            label.className = 'photo-filter-chip-name';
            label.textContent = f.name;
            chip.appendChild(label);

            if (!f.unlocked) {
                var lock = document.createElement('span');
                lock.className = 'photo-filter-chip-lock';
                lock.textContent = f.unlock_type === 'acorns'
                    ? f.cost + ' 🌰'
                    : '🔒';
                chip.appendChild(lock);
            }

            chip.addEventListener('click', function () {
                if (f.key !== _pendingFilterKey) _pendingFilterKey = null;
                if (f.unlocked) {
                    _composerFilterKey = f.key;
                    note.textContent = f.blurb;
                    note.className = 'photo-filter-note';
                    paintStrip();
                    repaint();
                    return;
                }
                if (f.unlock_type === 'acorns') {
                    _offerFilterPurchase(f, note, paintStrip, repaint);
                } else {
                    note.textContent = f.requirement + ' to unlock this one.';
                    note.className = 'photo-filter-note is-locked';
                }
            });
            strip.appendChild(chip);
        });
    }

    sendBtn.addEventListener('click', function () {
        if (solo) {
            _savePhotoLocally(canvas, sendBtn, objectUrl);
            return;
        }
        _sendPhoto(teamId, canvas, caption.value.trim(), sendBtn, objectUrl);
    });

    paintStrip();
    repaint();
    note.textContent = _rickieOff() ? 'Pick a look.' : 'Pick a look. Rickie has opinions.';
}

// Two taps, not one.
//
// A priced chip looked exactly like a free one, so a single exploratory tap
// spent the acorns instantly and irreversibly. An independent reviewer spent
// two thirds of everything they had earned by tapping a chip to see what it
// looked like. Acorns take days to earn and nothing refunds them, so the first
// tap now only asks.
var _pendingFilterKey = null;

async function _offerFilterPurchase(filter, note, paintStrip, repaint) {
    if (_photoAcorns < filter.cost) {
        _pendingFilterKey = null;
        note.className = 'photo-filter-note is-locked';
        note.textContent = 'That one costs ' + filter.cost + ' acorns — you have '
            + _photoAcorns + '. Acorns come from showing up.';
        return;
    }
    if (_pendingFilterKey !== filter.key) {
        _pendingFilterKey = filter.key;
        note.className = 'photo-filter-note';
        note.textContent = filter.name + ' costs ' + filter.cost
            + ' acorns, and you have ' + _photoAcorns
            + '. Tap it again to spend them.';
        return;
    }
    _pendingFilterKey = null;
    note.className = 'photo-filter-note';
    note.textContent = 'Unlocking ' + filter.name + '…';

    var result = await api('/api/photo-filters/' + filter.key + '/unlock', 'POST');
    if (!result || result.status !== 200) {
        note.className = 'photo-filter-note is-locked';
        note.textContent = "Couldn't unlock that one just now.";
        return;
    }
    _photoAcorns = result.data.acorns_available;
    filter.unlocked = true;
    _composerFilterKey = filter.key;
    note.textContent = filter.name + ' unlocked. ' + _photoAcorns + ' acorns left.';
    paintStrip();
    repaint();
    if (currentUser) loadUserPreferences();
}

function _closePhotoComposer() {
    if (_composerOverlay) {
        _composerOverlay.remove();
        _composerOverlay = null;
    }
    _composerImage = null;
    _pendingFilterKey = null;      // the next tap on a priced filter asks again
    document.body.style.overflow = _teamPanelOverlay && _teamPanelOverlay.classList.contains('open')
        ? 'hidden' : '';
}

function _savePhotoLocally(canvas, sendBtn, objectUrl) {
    sendBtn.disabled = true;
    sendBtn.textContent = 'Saving…';
    canvas.toBlob(function (blob) {
        if (!blob) {
            sendBtn.disabled = false;
            sendBtn.textContent = 'Save to my phone';
            return;
        }
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'streakfit-' + Date.now() + '.jpg';
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        if (objectUrl) URL.revokeObjectURL(objectUrl);
        sendBtn.textContent = 'Saved ✓';
        setTimeout(_closePhotoComposer, 900);
    }, 'image/jpeg', PHOTO_JPEG_QUALITY);
}


async function _sendPhoto(teamId, canvas, caption, sendBtn, objectUrl) {
    var epoch = _accountEpoch;             // this does not go through api()
    var overlay = _composerOverlay;
    function closeMine() { if (_composerOverlay === overlay) _closePhotoComposer(); }
    sendBtn.disabled = true;
    sendBtn.textContent = 'Sending…';

    var blob = await new Promise(function (resolve) {
        canvas.toBlob(resolve, 'image/jpeg', PHOTO_JPEG_QUALITY);
    });
    // Signed out meanwhile: the reset closed this composer. Sending now would
    // use the next person's token, and showing the answer, their panel.
    if (epoch !== _accountEpoch) return;
    if (!blob) {
        sendBtn.disabled = false;
        sendBtn.textContent = 'Send to team';
        return;
    }

    var form = new FormData();
    form.append('photo', blob, 'streakfit.jpg');
    if (caption) form.append('caption', caption);
    if (_composerFilterKey && _composerFilterKey !== 'none') {
        form.append('filter_key', _composerFilterKey);
    }

    var token = localStorage.getItem('streakfit_token');
    var resp;
    try {
        resp = await fetch('/api/teams/' + teamId + '/photos', {
            method: 'POST',
            headers: { 'Authorization': 'Bearer ' + token },   // no Content-Type: the browser sets the boundary
            body: form,
        });
    } catch (e) {
        sendBtn.disabled = false;
        sendBtn.textContent = 'Send to team';
        return;
    }

    if (objectUrl) URL.revokeObjectURL(objectUrl);

    if (!resp.ok) {
        var problem = await resp.json().catch(function () { return {}; });
        if (epoch !== _accountEpoch) return;
        sendBtn.disabled = false;
        sendBtn.textContent = 'Send to team';
        var msg = problem.message
            || (problem.error === 'team_photo_quota_reached' ? "This team's album is full." : null)
            || (resp.status === 429 ? "That's a lot of photos at once — try again in a minute." : null)
            || "Couldn't send that photo — try again.";
        alertlessPhotoError(msg);
        closeMine();
        return;
    }

    var message = await resp.json();
    if (epoch !== _accountEpoch) return;
    closeMine();

    var empty = _teamPanelThread && _teamPanelThread.querySelector('.team-panel-empty');
    if (empty) empty.remove();
    if (_teamPanelTeamId === teamId) _appendTeamMsg(message);
}


// The today strip: Rickie, one line from him, and the streak at the size the
// streak deserves. It replaces a bordered notice inside the mission card, and
// it is the first thing on the page for a reason — what can I do now, and how
// am I doing, answered before any scrolling.
// Put the person's name on a greeting, sometimes.
//
// The display name setting shipped with nowhere to show itself: it reached only
// the Ask Rickie system prompt, so somebody could type their name, save it, and
// never once see the app use it. An independent review called that "reads as
// broken", and it was right — a setting that changes nothing observable is
// worse than no setting.
//
// Sometimes, not always. A companion who opens every single greeting with your
// name is a salesperson. Deterministic per day rather than random, so it does
// not flicker between re-renders of the same screen.
// `dayOverride` exists so this is testable. Without it a check of "does the
// name ever reach the greeting" is a one-in-three coin flip on the day it runs,
// which is a flaky test dressed up as a feature test.
function _withName(line, dayOverride) {
    if (!line || isGuest) return line;
    var name = currentUser && currentUser.rickie_calls_you;
    if (!name) return line;                       // no safe name: use none
    var day = (dayOverride === undefined)
        ? Math.floor(Date.now() / 86400000) : dayOverride;
    if (day % 3 !== 0) return line;
    return line.replace(/[.!?]?$/, ', ' + name + '.');
}

function _renderTodayStrip(daily) {
    var greetingEl = document.getElementById('today-greeting');
    if (greetingEl) {
        if (_rickieNeutral()) {
            greetingEl.textContent = daily.completed_count >= 5
                ? 'Today’s mission is done.'
                : 'Today’s mission is ready.';
        } else {
            if (!_cachedGreetingLine) {
                var pool = isGuest ? 'guest' : _rickieTimeOfDayPool();
                _cachedGreetingLine = _withName(_pickRickieLine(pool));
            }
            // A separate line once the mission is done. Appending to the
            // pre-mission greeting produced things like "The day's not over
            // yet. That's today done."
            if (daily.completed_count >= 5) {
                if (!_cachedDoneLine) _cachedDoneLine = _pickRickieLine('missionComplete');
                greetingEl.textContent = _cachedDoneLine;
            } else {
                greetingEl.textContent = _cachedGreetingLine;
            }
        }
    }

    var avatar = document.getElementById('today-rickie');
    if (avatar) avatar.src = RICKIE_EXPRESSION_SVG[currentRickieExpression] || RICKIE_EXPRESSION_SVG.neutral;

    var slot = document.getElementById('today-streak-slot');
    if (!slot) return;
    slot.innerHTML = '';

    var streak = (currentUser && currentUser.current_streak) || 0;
    if (streak > 0) {
        var row = document.createElement('p');
        row.className = 'today-streak';
        var n = document.createElement('span');
        n.className = 'today-streak-number';
        n.textContent = '\uD83D\uDD25 ' + streak;
        var label = document.createElement('span');
        label.className = 'today-streak-label';
        label.textContent = streak === 1 ? 'day streak' : 'day streak';
        row.appendChild(n);
        row.appendChild(label);
        slot.appendChild(row);
        return;
    }

    // No streak yet, or none right now. This says what is available today and
    // never what was lost — there is no "your streak ended" state anywhere in
    // StreakFit, by design.
    var none = document.createElement('p');
    none.className = 'today-streak-none';
    // A guest has no streak to start: nothing in guest mode is saved (R1 D5).
    none.textContent = daily.completed_count >= 5
        ? (isGuest ? 'Today’s five, done.' : 'Day 1. The streak starts here.')
        : 'Finish all five to start a streak.';
    slot.appendChild(none);
}


// ── Rickie's voice ──────────────────────────────────────────────────────────────
// Every line in here follows the same rules, everywhere Rickie speaks:
// he never guilts, nags, pressures, compares, or manipulates. He notices,
// celebrates, encourages, and keeps it short. This is the single library —
// every Rickie-voiced surface in the app (greeting, reactions, Journey,
// Rise Again, Memory Book) draws from it, so his voice stays consistent
// instead of each surface inventing its own tone.
var RICKIE_LINES = {
    morning: [
        "Morning! Rickie's already up.",
        "Good morning. Ready when you are.",
        "Rise and shine.",
        "A fresh morning, a fresh mission.",
        "Rickie had an acorn for breakfast.",
        "Morning light looks good on you."
    ],
    afternoon: [
        "Afternoon! Rickie's here.",
        "Halfway through the day — nice.",
        "Afternoon check-in: Rickie's around.",
        "Hope your day's going well so far.",
        "Rickie's taking a break too. Join him?",
        "Good afternoon. Whenever you're ready."
    ],
    evening: [
        "Evening! Rickie's winding down too.",
        "Ending the day on a good note.",
        "Evenings are for showing up too.",
        "Rickie likes evening visits best.",
        "Good evening. Rickie's here.",
        "The day's not over yet."
    ],
    missionComplete: [
        "Nice work. That one counts.",
        "We showed up today.",
        "That was a good step.",
        "Rickie saw that.",
        "A little stronger, one move at a time.",
        "That's how a journey gets built.",
        "You added something good today.",
        "Small wins still count.",
        "Rickie is proud of that one.",
        "That's one more for the books.",
        "Something's different about today already.",
        "That's the hard part done — starting.",
        "One down. The rest are easier.",
        "Nice. Onward."
    ],
    brainBoostCorrect: [
        "Good thinking.",
        "Rickie likes that answer.",
        "That brain got some exercise too.",
        "Sharp.",
        "Rickie's impressed.",
        "You got it."
    ],
    brainBoostIncorrect: [
        "Nice try. We learned something.",
        "Curious counts too.",
        "Close enough to count as trying.",
        "Rickie still thinks that was a good guess.",
        "Now you know for next time."
    ],
    levelUp: [
        "Level up! Look at you.",
        "New level, same great you.",
        "Rickie's throwing acorns in the air right now.",
        "That's a new chapter.",
        "Leveled up. Rickie's doing a little dance.",
        "Onward and upward."
    ],
    perfectMission: [
        "All five, done. Rickie's impressed.",
        "A perfect day for showing up.",
        "Every single one. Nice.",
        "That's a clean sweep.",
        "Rickie counted. All five.",
        "Full mission, no shortcuts."
    ],
    firstMission: [
        "Your very first mission. Rickie will remember this one.",
        "That's the first of many.",
        "Welcome to the journey — that was mission one.",
        "First one's done. Rickie's excited for what's next.",
        "That's how it starts."
    ],
    firstWeek: [
        "A whole week. That's real.",
        "Seven days — Rickie's genuinely impressed.",
        "One week in the books.",
        "That's a habit forming.",
        "A week together. Rickie likes this."
    ],
    // Distinct from `milestone`, which is written for *browsing* the Memory
    // Book ("Rickie flips back through these sometimes") -- the wrong register
    // for the moment one is earned, and plainly wrong for a first one.
    // Rickie at a challenge: pleased and a little competitive, never a referee.
    // He has opinions about the challenge, never about the person.
    // The first movement of a day, before any streak or level is involved.
    // This is the moment a solo user most needs someone to notice, and the one
    // the product previously passed over in silence.
    firstMoveOfDay: [
        "There it is. First one of the day.",
        "Rickie was hoping you'd show up.",
        "Day's officially started now.",
        "One down. Rickie's paying attention.",
        "That's the hardest one out of the way.",
    ],
    challengeDone: [
        "Challenge accepted, challenge finished.",
        "Rickie watched the whole thing. Solid work.",
        "That's how that's done.",
        "Rickie would have joined in, but somebody had to hold the snacks.",
        "Consider it proven.",
        "Rickie is telling everyone about this one.",
    ],
    milestoneUnlocked: [
        "That one's worth keeping.",
        "Rickie's adding this to the book.",
        "A new one for the collection.",
        "That just became a milestone.",
        "Something to look back on later.",
        "Rickie noticed that one."
    ],
    milestone: [
        "Rickie's been keeping track — you've earned a few of these.",
        "Look at everything you've built so far.",
        "Rickie flips back through these sometimes. Good stuff in here.",
        "A few milestones deep already.",
        "Every one of these took showing up.",
        "Rickie's proud of this collection."
    ],
    general: [
        "Every little adventure counts.",
        "You're building something that lasts.",
        "Rickie can't wait to see what you do next.",
        "One step today, a whole journey over time.",
        "Rickie's cheering you on.",
        "Small moves add up to big stories.",
        "This is the good kind of building — slow and steady.",
        "Rickie's glad you're here."
    ],
    guest: [
        "Trying things out? Rickie approves.",
        "No pressure — look around as long as you like.",
        "Guest or not, Rickie's glad you showed up.",
        "Take your time deciding.",
        "Rickie likes new faces."
    ],
    returning: [
        "You came back. That's what matters.",
        "Welcome back.",
        "Good to see you again.",
        "Rickie kept your spot.",
        "Whenever you're ready, Rickie's here.",
        "However long it's been, you're here now.",
        "Let's pick up where we left off."
    ],
    fun: [
        "Rickie once tried to do a push-up. It did not go well.",
        "Fun fact: raccoons wash their food. Rickie is very committed to this.",
        "Rickie thinks acorns are underrated as currency.",
        "If Rickie had thumbs, he'd give you one up right now.",
        "Rickie's favorite exercise is naps. Unofficially.",
        "Somewhere, a raccoon is proud of you.",
        "Rickie's been told he has good posture for a raccoon.",
        "This message brought to you by a very supportive raccoon."
    ]
};

var _lastRickieLineByPool = {};

// Picks from a named pool in RICKIE_LINES, never repeating the immediately
// previous pick *within that same pool* (each pool tracks its own history,
// so an exercise-completion pick can't be blocked by a Brain Boost pick).
// Avoids the last FEW lines, not just the last one.
//
// Blocking only the immediately previous string is enough to stop a literal
// repeat and not enough to stop the feeling of one: an independent walkthrough
// of five exercises in a row got "Rickie noticed that." twice and then "Rickie
// saw that.", all three distinct strings and all three the same sentence. A
// third of the pool is remembered, so a short session spreads across it.
var _RECENT_LINE_MEMORY = 3;

function _pickRickieLine(poolKey) {
    var pool = RICKIE_LINES[poolKey];
    if (!pool || pool.length === 0) return '';
    if (pool.length === 1) return pool[0];
    var recent = _lastRickieLineByPool[poolKey];
    if (!Array.isArray(recent)) recent = recent ? [recent] : [];
    var depth = Math.min(_RECENT_LINE_MEMORY, pool.length - 1);
    var eligible = pool.filter(function (line) { return recent.indexOf(line) === -1; });
    if (!eligible.length) eligible = pool;
    var choice = eligible[Math.floor(Math.random() * eligible.length)];
    recent.push(choice);
    while (recent.length > depth) recent.shift();
    _lastRickieLineByPool[poolKey] = recent;
    return choice;
}

function _rickieTimeOfDayPool() {
    var hour = new Date().getHours();
    if (hour < 12) return 'morning';
    if (hour < 18) return 'afternoon';
    return 'evening';
}

// ── Rickie preference gating ─────────────────────────────────────────────────
// Guests always get 'full' — no persisted preference exists for them, and the
// mode selector is registered-users-only. Defaults to 'full' if currentUser
// hasn't loaded yet, matching the server-side default.
function _rickieMode() {
    if (isGuest || !currentUser) return 'full';
    return currentUser.rickie_mode || 'full';
}

function _rickieAllowsFun() {
    return _rickieMode() === 'full';
}

// Rickie Off (owner decision 2026-11-11): no Rickie at all. No mascot image,
// no Rickie-voiced line, no toast, no roaming, no Ask Rickie; neutral wording
// replaces his lines and every fitness feature keeps working. The server
// refuses /api/coach for these accounts too, so hiding the button is not the
// only thing standing between an Off account and the model.
function _rickieOff() {
    return _rickieMode() === 'off';
}

// Ask Rickie is a capability (/api/me -> capabilities.ask_rickie). Locked,
// unanswered-age accounts (and teens, if STREAKFIT_TEEN_CAPABILITIES leaves it
// out) do not have it: the server answers 403, and since tester
// round 1 (B1, 2026-12-18) the page does not offer it either. Guests and a
// not-yet-loaded account keep the old behaviour; only an explicit false hides.
function _askRickieAllowed() {
    if (isGuest || !currentUser || !currentUser.capabilities) return true;
    return currentUser.capabilities.ask_rickie !== false;
}

// Every place that already had a plain, "just the facts" wording for Minimal
// uses the same wording for Off.
function _rickieNeutral() {
    var mode = _rickieMode();
    return mode === 'minimal' || mode === 'off';
}

// Images, the roamer, the Ask Rickie button and panel, his team chat lines
// and the roaming setting are hidden by one class on <body> (style.css,
// "Rickie Off"); the text is handled where it is written. Called whenever
// the account or its mode may have changed.
function _syncRickiePresence() {
    var off = _rickieOff();
    document.body.classList.toggle('rickie-off', off);
    var noCoach = !_askRickieAllowed();
    document.body.classList.toggle('no-ask-rickie', noCoach);
    if (noCoach && _coachPanel) _coachPanel.hidden = true;
    if (!off) return;
    // Anything of his already on screen goes too: switching to Off from the
    // settings menu must not leave an open coach panel or a queued toast.
    if (_coachPanel) _coachPanel.hidden = true;
    _rickieToastQueue = [];
    if (_rickieReactionHideTimer) { clearTimeout(_rickieReactionHideTimer); _rickieReactionHideTimer = null; }
    if (_rickieReactionRemoveTimer) { clearTimeout(_rickieReactionRemoveTimer); _rickieReactionRemoveTimer = null; }
    _rickieToastPlaying = false;
    var toast = document.getElementById('rickie-reaction');
    if (toast) toast.hidden = true;
}

// Reaction toasts: full shows every time; quiet only for milestone-significant
// moments (mission complete, perfect mission, first mission, level-up) and
// never for Brain Boost or exercises 1-4; minimal and off show none.
function _rickieAllowsReaction(isMilestoneMoment) {
    var mode = _rickieMode();
    if (mode === 'minimal' || mode === 'off') return false;
    if (mode === 'quiet') return !!isMilestoneMoment;
    return true;
}

// ── R1.5.2 Expression Engine ─────────────────────────────────────────────────
// Which SVG each expression maps to. Neutral/Happy/Proud/Curious are real
// Phase A assets; the rest have no dedicated art yet (Phase B), so they fall
// back to the closest existing expression rather than a broken image.
// Dec 2026: Tim's approved 3D stills (static/rickie3d/README.md). The name
// RICKIE_EXPRESSION_SVG is kept so nothing else has to change; the old SVGs
// stay in static/ for an easy revert.
var RICKIE_EXPRESSION_SVG = {
    neutral:     '/static/rickie3d/rickie_face_sm.webp',
    happy:       '/static/rickie3d/rickie_happy_lg.webp',
    proud:       '/static/rickie3d/rickie_proud_lg.webp',
    curious:     '/static/rickie3d/rickie_curious_lg.webp',
    celebrating: '/static/rickie3d/rickie_proud_lg.webp',   // placeholder — no dedicated asset yet
    encouraging: '/static/rickie3d/rickie_face_sm.webp',    // placeholder — no dedicated asset yet
    thinking:    '/static/rickie3d/rickie_thinking_lg.webp', // no trigger reaches this yet
    cozy:        '/static/rickie3d/rickie_face_sm.webp'     // placeholder — no trigger reaches this yet either
};

var currentRickieExpression = 'neutral';

// Single source of truth for "what should Rickie's face look like right now."
// Reuses the exact same signals the R1.6 reaction-line system already computes
// (firstMissionEver, leveledUp, completed_count === 5) in the same priority
// order (first_mission > level_up > perfect_mission > mission_complete) —
// this is not a second priority system, it's the same one read differently.
function getRickieExpression(eventContext) {
    eventContext = eventContext || {};
    switch (eventContext.type) {
        case 'mission_complete':
            if (eventContext.firstMissionEver) return 'celebrating';
            if (eventContext.leveledUp) return 'celebrating';
            if (eventContext.perfectMission) return 'proud';
            return 'happy';
        case 'brain_boost_correct':
            return 'curious';
        case 'returning_user':
            return 'encouraging';
        case 'guest_mode':
        case 'idle_dashboard':
        default:
            return 'neutral';
    }
}

// Pushes currentRickieExpression to every surface that shows Rickie's face.
// Minimal mode always displays neutral regardless of the computed expression —
// same "branding only" rule _updateRickieMoodBadge already applies to the mood
// badge, applied here to the avatar itself.
// How long a celebration owns Rickie's face. Long enough to outlast the
// dashboard re-render that fires 480ms after a completion.
var _expressionHoldUntil = 0;

function _holdExpression(ms) { _expressionHoldUntil = Date.now() + (ms || 6000); }

function _applyRickieExpression() {
    _syncRickiePresence();
    var expr = _rickieNeutral() ? 'neutral' : currentRickieExpression;
    var src = RICKIE_EXPRESSION_SVG[expr] || RICKIE_EXPRESSION_SVG.neutral;
    var avatarEls = document.querySelectorAll(
        '.journey-avatar, .rickie-avatar-sm, .rickie-reaction-avatar, .coach-avatar, '
        + '.mb-avatar, .today-rickie'
    );
    avatarEls.forEach(function (el) { el.src = src; });
    // Mode changes land here too: Minimal/Off stop the idle blink and breath.
    if (_rickieAnimFace) _syncRickieAnim();
}

function _summarizeProgress(data) {
    if (!data) return { xp: 0, acorns: 0, leveledUp: false };
    return {
        xp: data.xp_awarded || 0,
        acorns: data.acorns_awarded || 0,
        leveledUp: !!data.leveled_up,
        newLevel: data.new_level,
        levelTitle: data.level_title
    };
}

function _prefersReducedMotion() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

// A small, dependency-free confetti burst for the moments that have earned it:
// a full 5/5 mission and a level-up. Kept short and restrained — a little
// celebration, never a party popper in your face. Skipped entirely when the
// user prefers reduced motion (and, at the call sites, whenever Rickie is in a
// quieter mode, so it stays consistent with the toast).
var CONFETTI_COLORS = ['#4f46e5', '#7c3aed', '#f59e0b', '#059669', '#ec4899'];

function fireConfetti(origin) {
    if (_prefersReducedMotion()) return;

    var ox = window.innerWidth / 2;
    var oy = window.innerHeight * 0.32;
    if (origin && origin.getBoundingClientRect) {
        var r = origin.getBoundingClientRect();
        if (r.width) { ox = r.left + r.width / 2; oy = r.top + r.height / 2; }
    }

    var layer = document.createElement('div');
    layer.className = 'confetti-layer';
    document.body.appendChild(layer);

    var COUNT = 26;
    var maxDur = 0;
    for (var i = 0; i < COUNT; i++) {
        var piece = document.createElement('span');
        piece.className = 'confetti-piece';
        var angle = (Math.PI * 2) * (i / COUNT) + (Math.random() - 0.5);
        var spread = 70 + Math.random() * 90;
        var tx = Math.cos(angle) * spread;
        var ty = Math.sin(angle) * spread * 0.7 + 80 + Math.random() * 120; // downward bias
        var rot = (Math.random() * 720 - 360) + 'deg';
        var dur = 0.9 + Math.random() * 0.6;
        maxDur = Math.max(maxDur, dur);
        piece.style.left = ox + 'px';
        piece.style.top = oy + 'px';
        piece.style.setProperty('--tx', tx.toFixed(1) + 'px');
        piece.style.setProperty('--ty', ty.toFixed(1) + 'px');
        piece.style.setProperty('--rot', rot);
        piece.style.setProperty('--dur', dur.toFixed(2) + 's');
        piece.style.background = CONFETTI_COLORS[i % CONFETTI_COLORS.length];
        if (i % 3 === 0) piece.style.borderRadius = '50%';
        layer.appendChild(piece);
    }

    setTimeout(function () {
        if (layer.parentNode) layer.parentNode.removeChild(layer);
    }, maxDur * 1000 + 200);
}

var _rickieReactionHideTimer = null;
var _rickieReactionRemoveTimer = null;

// Toasts are queued, not overwritten. Finishing a mission and unlocking a
// milestone happen in the same instant, and the second used to replace the
// first after 900ms -- so the biggest moment of a first day ("+60 XP, Level 2 —
// Adventurer") was on screen for under a second. Each reaction now plays for
// its full length and the next one waits its turn.
var _rickieToastQueue = [];
var _rickieToastPlaying = false;

// `summary.plain`: a confirmation that is not Rickie's line (leaving a team).
// It still shows under Off, without his face (style.css hides the avatar).
function showRickieReaction(line, summary) {
    if (_rickieOff() && !(summary && summary.plain)) return;
    _rickieToastQueue.push({ line: line, summary: summary || {} });
    if (!_rickieToastPlaying) _playNextRickieToast();
    // The roaming Rickie reacts too, and picks a different celebration each
    // time. Same event, same moment, two different bits of him.
    if (window.RickieRoam && !_rickieOff()) {
        window.RickieRoam.react((summary && summary.perfectMission)
            ? 'mission_done' : 'exercise_done');
    }
}

// Above the section nav, never on it.
//
// The toast is pinned a fixed distance from the bottom of the screen, and the
// nav is sticky at the bottom of the page, so on a phone they occupied the same
// strip: finishing a first mission put four toasts in a row — about 21 seconds
// — over the Today / Progress tabs. The nav is sticky rather than fixed, so
// where it actually is depends on the page length and the scroll position;
// measured, not assumed. Its height already includes the safe-area inset (it
// pads itself by it). When the nav is not on screen the stylesheet's own
// bottom, which carries the inset, applies unchanged.
var RICKIE_TOAST_GAP_PX = 12;

function _placeRickieToast() {
    var toast = document.getElementById('rickie-reaction');
    if (!toast || toast.hidden) return;
    var nav = document.getElementById('pane-nav');
    var lift = 0;
    if (nav && nav.getClientRects().length) {
        var r = nav.getBoundingClientRect();
        if (r.height > 0 && r.top < window.innerHeight && r.bottom > 0) {
            lift = window.innerHeight - r.top;
        }
    }
    toast.style.bottom = lift > 0 ? (lift + RICKIE_TOAST_GAP_PX) + 'px' : '';
}

window.addEventListener('resize', _placeRickieToast);
// Capture phase: a scroll inside any container moves a sticky nav too.
document.addEventListener('scroll', _placeRickieToast, { passive: true, capture: true });

function _playNextRickieToast() {
    var toast = document.getElementById('rickie-reaction');
    if (!toast) { _rickieToastQueue.length = 0; _rickieToastPlaying = false; return; }

    var next = _rickieToastQueue.shift();
    if (!next) {
        _rickieToastPlaying = false;
        return;
    }
    _rickieToastPlaying = true;

    var summary = next.summary;
    document.getElementById('rickie-reaction-line').textContent = next.line;

    var progressEl = document.getElementById('rickie-reaction-progress');
    var xp = summary.xp || 0;
    var acorns = summary.acorns || 0;
    if (xp > 0 || acorns > 0) {
        var parts = [];
        if (xp > 0) parts.push('+' + xp + ' XP');
        if (acorns > 0) parts.push('+' + acorns + ' 🌰');
        progressEl.textContent = parts.join('  ·  ');
        progressEl.hidden = false;
    } else {
        progressEl.hidden = true;
    }

    // `badge` is how a queued toast carries its own second line. The milestone
    // announcer used to set this element directly after calling show(), which
    // with a queue would have written onto whichever toast happened to be up.
    var levelUpEl = document.getElementById('rickie-reaction-levelup');
    var badge = summary.badge
        || (summary.leveledUp
            ? _pickRickieLine('levelUp') + ' 🎉 Level ' + summary.newLevel + ' — ' + summary.levelTitle
            : '');
    levelUpEl.textContent = badge;
    levelUpEl.hidden = !badge;

    toast.classList.toggle('celebrate', !!(summary.leveledUp || summary.celebrate));

    if (_rickieReactionHideTimer) clearTimeout(_rickieReactionHideTimer);
    if (_rickieReactionRemoveTimer) clearTimeout(_rickieReactionRemoveTimer);
    toast.classList.remove('leaving');
    toast.hidden = false;
    _placeRickieToast();

    // Confetti belongs to its own toast, so a queued celebration does not throw
    // it while a different line is still on screen.
    if (summary.confetti) fireConfetti(document.getElementById('daily-count-badge'));

    var displayMs = (summary.leveledUp || summary.celebrate) ? 4600 : 3600;
    _rickieReactionHideTimer = setTimeout(function () {
        toast.classList.add('leaving');
        _rickieReactionRemoveTimer = setTimeout(function () {
            toast.hidden = true;
            toast.classList.remove('leaving');
            // A short beat between reactions, so two celebrations read as two
            // moments rather than one flickering element.
            setTimeout(_playNextRickieToast, 280);
        }, 300);
    }, displayMs);
}

// A milestone used to unlock in silence -- the only way to find out you had
// passed 100 exercises was to open the Memory Book later and notice a line had
// changed. These are rare by design (the nearest is 100 exercises, roughly
// three weeks in), so they get their own beat rather than being folded into the
// completion toast, and they wait for that toast to clear so two celebrations
// don't stack on top of each other.
var _challengePhotoFilter = null;

// Earning something should say what it unlocked. Without this a person finished
// a mission, quietly gained a filter, and only met it later three taps deep in
// a composer.
function _announceFilters(filters) {
    if (!filters || !filters.length) return;
    if (!_rickieAllowsReaction(true)) return;
    filters.forEach(function (f) {
        showRickieReaction('New filter: ' + f.name, {
            badge: '\uD83D\uDCF8 ' + f.blurb,
            celebrate: true,
        });
    });
}

function _announceMilestones(milestones) {
    if (!milestones || !milestones.length) return;
    if (!_rickieAllowsReaction(true)) return;   // milestone-significant: quiet mode still shows these

    milestones.forEach(function (m) {
        showRickieReaction(_pickRickieLine('milestoneUnlocked'), {
            badge: '\uD83C\uDFC5 ' + m.label + ' unlocked',
            celebrate: true,
            confetti: true,
        });
    });
}


// ── Rickie's Memory Book ────────────────────────────────────────────────────────
// This is a scrapbook, not a stats page. Memories lead; numbers only ever
// support them. Never guilt, never shame, never mention missed days, never
// compare to other users.

var MEMORY_BOOK_PAGES = [
    { key: 'today',      title: '📖 Today' },
    { key: 'thisWeek',   title: '📖 Earlier this week' },
    { key: 'journey',    title: '📖 Your Journey' },
    { key: 'milestones', title: '📖 Your Milestones' },
    { key: 'notes',      title: "📖 Rickie's Notes" }
];

var MEMORY_EVENT_COPY = {
    mission_complete:    "You completed the day's mission.",
    perfect_mission:     "A perfect day — all five, done.",
    new_exercise:        "You tried something new.",
    brain_boost_attempt: "You gave a Brain Boost question a try.",
    brain_boost_correct: "You got a Brain Boost question right.",
    family_session:      "A family session happened."
};

// Event types that can repeat within one day get a count-aware line instead
// of one identical bullet per occurrence — a scrapbook summarizes, it
// doesn't itemize like a receipt.
var MEMORY_EVENT_COPY_MULTI = {
    new_exercise: function (n) {
        return n === 1 ? "You tried something new." : "You tried " + n + " new things.";
    },
    family_session: function (n) {
        return n === 1 ? "A family session happened." : n + " family sessions happened.";
    }
};

var MEMORY_CATEGORY_LABELS = {
    upper_body:   'Upper Body',
    lower_body:   'Lower Body',
    core:         'Core',
    mobility:     'Mobility',
    conditioning: 'Conditioning'
};

var MEMORY_MILESTONE_COPY = {
    first_mission:    { unlocked: "🎉 Your first mission — that's when this all began.",
                         locked:  "Your first mission is still ahead." },
    days_3:           { unlocked: "🎉 Three days of showing up. That's the hard part started.",
                         locked:  "days here so far, on the way to three." },
    exercises_25:     { unlocked: "🎉 25 exercises done. Properly under way now.",
                         locked:  "exercises completed so far, on the way to 25." },
    streak_7:         { unlocked: "🎉 A full week in a row. Your best streak yet stands at seven.",
                         locked:  "days in your best streak so far, on the way to seven." },
    brain_boost_10:   { unlocked: "🎉 10 Brain Boost questions answered. You're curious.",
                         locked:  "Brain Boost questions answered so far, on the way to 10." },
    exercises_50:     { unlocked: "🎉 50 exercises done. Halfway to a hundred.",
                         locked:  "exercises completed so far, on the way to 50." },
    streak_14:        { unlocked: "🎉 Two weeks in a row, at your best. That's a habit.",
                         locked:  "days in your best streak so far, on the way to fourteen." },
    exercises_100:    { unlocked: "🎉 100 exercises completed. That adds up to something real.",
                         locked:  "exercises completed so far, on the way to 100." },
    exercises_500:    { unlocked: "🎉 500 exercises completed. That's a lot of showing up.",
                         locked:  "exercises completed so far, on the way to 500." },
    brain_boost_100:  { unlocked: "🎉 100 Brain Boost questions answered. Rickie's impressed.",
                         locked:  "Brain Boost questions answered so far, on the way to 100." },
    xp_1000:          { unlocked: "🎉 1000 XP earned. A whole journey's worth.",
                         locked:  "XP earned so far, on the way to 1000." },
    acorns_100:       { unlocked: "🎉 100 acorns collected. Quite a stash.",
                         locked:  "acorns collected so far, on the way to 100." },
    level_10:         { unlocked: "🎉 Level 10 reached. Look how far you've come.",
                         locked:  "Still climbing toward Level 10." }
};

var _mbOverlay = null;
var _mbData = null;
var _mbPageIndex = 0;

function _mbDateOnly(isoString) {
    return isoString.slice(0, 10);
}

function _mbRelativeDayLabel(isoDateStr, todayStr) {
    var d = new Date(isoDateStr + 'T00:00:00');
    var today = new Date(todayStr + 'T00:00:00');
    var diffDays = Math.round((today - d) / 86400000);
    if (diffDays === 0) return 'Today';
    if (diffDays === 1) return 'Yesterday';
    return diffDays + ' days ago';
}

// Groups events by type (order = first-seen, which is newest since the
// timeline arrives newest-first) and returns one warm, count-aware line per
// type rather than one bullet per raw event.
function _mbGroupEventLines(events) {
    var counts = {};
    var order = [];
    events.forEach(function (e) {
        if (!counts[e.event_type]) { counts[e.event_type] = 0; order.push(e.event_type); }
        counts[e.event_type]++;
    });
    return order.map(function (type) {
        var n = counts[type];
        if (MEMORY_EVENT_COPY_MULTI[type]) return MEMORY_EVENT_COPY_MULTI[type](n);
        return MEMORY_EVENT_COPY[type] || "Something good happened.";
    });
}

function _mbEl(tag, className, text) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
}

function _mbBuildToday(data) {
    var frag = document.createDocumentFragment();
    var todayStr = new Date().toISOString().slice(0, 10);
    var events = (data.timeline || []).filter(function (e) {
        return _mbDateOnly(e.created_at) === todayStr;
    });

    if (events.length === 0) {
        frag.appendChild(_mbEl('p', 'mb-empty', "Nothing written down yet today — Rickie's ready whenever you are."));
        return frag;
    }

    var list = _mbEl('ul', 'mb-memory-list');
    _mbGroupEventLines(events).forEach(function (line) {
        list.appendChild(_mbEl('li', 'mb-memory-item', line));
    });
    frag.appendChild(list);
    return frag;
}

function _mbBuildThisWeek(data) {
    var frag = document.createDocumentFragment();
    var todayStr = new Date().toISOString().slice(0, 10);
    var weekAgo = new Date();
    weekAgo.setDate(weekAgo.getDate() - 7);
    var weekAgoStr = weekAgo.toISOString().slice(0, 10);

    var events = (data.timeline || []).filter(function (e) {
        var d = _mbDateOnly(e.created_at);
        return d !== todayStr && d >= weekAgoStr;
    });

    if (events.length === 0) {
        frag.appendChild(_mbEl('p', 'mb-empty', "Nothing from earlier this week yet — today's page is still being written."));
        return frag;
    }

    var byDay = {};
    var order = [];
    events.forEach(function (e) {
        var d = _mbDateOnly(e.created_at);
        if (!byDay[d]) { byDay[d] = []; order.push(d); }
        byDay[d].push(e);
    });

    order.forEach(function (d) {
        frag.appendChild(_mbEl('p', 'mb-day-label', _mbRelativeDayLabel(d, todayStr)));
        var list = _mbEl('ul', 'mb-memory-list');
        _mbGroupEventLines(byDay[d]).forEach(function (line) {
            list.appendChild(_mbEl('li', 'mb-memory-item', line));
        });
        frag.appendChild(list);
    });
    return frag;
}

function _mbBuildJourney(data) {
    var frag = document.createDocumentFragment();
    var level      = (currentUser && currentUser.level) || 1;
    var title      = (currentUser && currentUser.level_title) || 'Explorer';
    var xpToNext   = (currentUser && currentUser.xp_to_next_level) || 0;
    var daysActive = data.lifetime.days_active || 0;

    frag.appendChild(_mbEl('p', 'mb-journey-line',
        "Right now you're Level " + level + " — " + title + "."));
    frag.appendChild(_mbEl('p', 'mb-journey-sub',
        xpToNext + " XP until the next chapter."));
    frag.appendChild(_mbEl('p', 'mb-journey-line',
        "You've shown up on " + daysActive + (daysActive === 1 ? ' day' : ' days') + " so far."));
    frag.appendChild(_mbEl('p', 'mb-journey-sub',
        '🌰 ' + (data.lifetime.acorns_total || 0) + ' acorns collected along the way.'));
    return frag;
}

function _mbBuildMilestones(data) {
    var frag = document.createDocumentFragment();
    var milestones = data.milestones || [];

    var list = _mbEl('ul', 'mb-milestone-list');
    milestones.forEach(function (m) {
        var copy = MEMORY_MILESTONE_COPY[m.key];
        var item = _mbEl('li', 'mb-milestone-item' + (m.unlocked ? ' unlocked' : ''));
        if (m.unlocked) {
            var unlockedText = copy ? copy.unlocked : ('🎉 ' + m.label);
            if (_rickieOff()) unlockedText = unlockedText.replace(/ Rickie's impressed\./, '');
            item.textContent = unlockedText;
        } else {
            var prefix = m.progress + ' / ' + m.target + ' — ';
            item.textContent = '🔒 ' + prefix + (copy ? copy.locked : m.label.toLowerCase());
        }
        list.appendChild(item);
    });
    frag.appendChild(list);
    return frag;
}

function _mbBuildNotes(data) {
    var frag = document.createDocumentFragment();
    var notes = [];
    var lifetime = data.lifetime;
    var favorites = data.favorites;

    var off = _rickieOff();
    if (lifetime.missions_completed >= 1) {
        notes.push(off ? "Your first mission is where this all started."
                       : "Rickie remembers your first mission — that's when this all started.");
    }
    // "Done most often", not "your favourite". The app picks the five daily
    // moves, so the user never chose one — a preference claim was never
    // something this data could support, however much data there is.
    if (favorites.favorite_exercise) {
        notes.push("You've done " + favorites.favorite_exercise
            + " more than anything else so far.");
    }
    if (favorites.favorite_category) {
        var label = MEMORY_CATEGORY_LABELS[favorites.favorite_category] || favorites.favorite_category;
        notes.push("Most of your moves so far have been " + label + ".");
    }
    if (lifetime.days_active >= 1) {
        notes.push("You've shown up on " + lifetime.days_active +
            (lifetime.days_active === 1 ? ' different day.' : ' different days.') + " That's not nothing.");
    }
    if (currentUser && currentUser.level_title) {
        notes.push("Right now, your title is " + currentUser.level_title + "."
            + (off ? '' : " Rickie's excited to see what's next."));
    }
    var unlockedCount = (data.milestones || []).filter(function (m) { return m.unlocked; }).length;
    if (unlockedCount >= 2 && !off) {
        notes.push(_pickRickieLine('milestone'));
    }
    // A small, occasional aside — not on every visit, just often enough to
    // feel like Rickie sometimes says something a little different.
    // Quiet/minimal never get the fun pool.
    if (_rickieAllowsFun() && Math.random() < 0.25) {
        notes.push(_pickRickieLine('fun'));
    }

    if (notes.length === 0) {
        frag.appendChild(_mbEl('p', 'mb-empty', off
            ? 'Nothing here yet — it fills in as you move.'
            : "Rickie hasn't written anything yet — let's make a memory today."));
        return frag;
    }

    var list = _mbEl('ul', 'mb-memory-list');
    notes.forEach(function (n) { list.appendChild(_mbEl('li', 'mb-memory-item', n)); });
    frag.appendChild(list);
    return frag;
}

var MEMORY_BOOK_BUILDERS = {
    today:      _mbBuildToday,
    thisWeek:   _mbBuildThisWeek,
    journey:    _mbBuildJourney,
    milestones: _mbBuildMilestones,
    notes:      _mbBuildNotes
};

function _renderMemoryBookPage() {
    if (!_mbOverlay || !_mbData) return;
    var pageDef = MEMORY_BOOK_PAGES[_mbPageIndex];

    document.getElementById('mb-page-title').textContent =
        (pageDef.key === 'notes' && _rickieOff()) ? '📖 Notes' : pageDef.title;

    var pageContent = document.getElementById('mb-page-content');
    pageContent.innerHTML = '';
    pageContent.appendChild(MEMORY_BOOK_BUILDERS[pageDef.key](_mbData));

    document.getElementById('mb-prev').disabled = _mbPageIndex === 0;
    document.getElementById('mb-next').disabled = _mbPageIndex === MEMORY_BOOK_PAGES.length - 1;

    var dots = document.getElementById('mb-dots');
    dots.innerHTML = '';
    MEMORY_BOOK_PAGES.forEach(function (p, i) {
        var dot = _mbEl('span', 'mb-dot' + (i === _mbPageIndex ? ' active' : ''));
        dots.appendChild(dot);
    });
}

function _mbGoToPage(index) {
    if (index < 0 || index >= MEMORY_BOOK_PAGES.length) return;
    _mbPageIndex = index;
    _renderMemoryBookPage();
}

function closeMemoryBook() {
    if (_mbOverlay) {
        _mbOverlay.classList.remove('open');
        document.body.style.overflow = '';
    }
}

async function openMemoryBook() {
    if (!_mbOverlay) {
        _mbOverlay = document.createElement('div');
        _mbOverlay.className = 'mb-overlay';
        _mbOverlay.setAttribute('role', 'dialog');
        _mbOverlay.setAttribute('aria-modal', 'true');
        _mbOverlay.setAttribute('aria-labelledby', 'mb-page-title');
        _mbOverlay.addEventListener('click', function (e) {
            if (e.target === _mbOverlay) closeMemoryBook();
        });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && _mbOverlay.classList.contains('open')) closeMemoryBook();
        });

        var book = _mbEl('div', 'mb-book');

        var closeBtn = _mbEl('button', 'mb-close', '✕');
        closeBtn.id = 'mb-close';
        closeBtn.setAttribute('aria-label', 'Close Memory Book');
        closeBtn.addEventListener('click', closeMemoryBook);

        var header = _mbEl('div', 'mb-header');
        var avatar = document.createElement('img');
        avatar.className = 'mb-avatar';
        avatar.src = RICKIE_EXPRESSION_SVG.neutral;
        avatar.alt = '';
        var headerText = _mbEl('div', 'mb-header-text');
        var mbTitle = _mbEl('h2', 'mb-title', '');
        mbTitle.id = 'mb-title';
        var mbSubtitle = _mbEl('p', 'mb-subtitle', '');
        mbSubtitle.id = 'mb-subtitle';
        headerText.appendChild(mbTitle);
        headerText.appendChild(mbSubtitle);
        header.appendChild(avatar);
        header.appendChild(headerText);

        var pageTitle = _mbEl('h3', 'mb-page-title');
        pageTitle.id = 'mb-page-title';

        var pageContent = _mbEl('div', 'mb-page-content');
        pageContent.id = 'mb-page-content';

        var nav = _mbEl('div', 'mb-nav');
        var prevBtn = _mbEl('button', 'mb-nav-btn', '‹');
        prevBtn.id = 'mb-prev';
        prevBtn.setAttribute('aria-label', 'Previous page');
        prevBtn.addEventListener('click', function () { _mbGoToPage(_mbPageIndex - 1); });
        var dots = _mbEl('div', 'mb-dots');
        dots.id = 'mb-dots';
        var nextBtn = _mbEl('button', 'mb-nav-btn', '›');
        nextBtn.id = 'mb-next';
        nextBtn.setAttribute('aria-label', 'Next page');
        nextBtn.addEventListener('click', function () { _mbGoToPage(_mbPageIndex + 1); });
        nav.appendChild(prevBtn);
        nav.appendChild(dots);
        nav.appendChild(nextBtn);

        book.appendChild(closeBtn);
        book.appendChild(header);
        book.appendChild(pageTitle);
        book.appendChild(pageContent);
        book.appendChild(nav);

        _mbOverlay.appendChild(book);
        document.body.appendChild(_mbOverlay);
    }

    // Set on every open, not once: the mode can change between openings.
    var off = _rickieOff();
    document.getElementById('mb-title').textContent = off ? 'Your Memory Book' : "Rickie's Memory Book";
    document.getElementById('mb-subtitle').textContent = off
        ? "What you've done so far." : "Let's remember what we've done together.";
    document.getElementById('mb-page-content').innerHTML = off
        ? '<p class="mb-empty">Opening the pages…</p>'
        : '<p class="mb-empty">Rickie is turning the pages…</p>';
    _mbOverlay.classList.add('open');
    document.body.style.overflow = 'hidden';
    _applyRickieExpression();

    // Nothing to page through until this account's own book has arrived.
    _mbData = null;
    _mbPageIndex = 0;
    var result = await api('/api/memory-book');
    if (!result) return;      // signed out meanwhile: the reset closed the book
    if (result.status !== 200) {
        document.getElementById('mb-page-content').innerHTML = _rickieOff()
            ? '<p class="mb-empty">Couldn\'t open the pages — try again in a moment.</p>'
            : '<p class="mb-empty">🦝 Rickie couldn\'t quite find the pages — try again in a moment.</p>';
        return;
    }

    _mbData = result.data;
    _mbPageIndex = 0;
    _renderMemoryBookPage();
}

// ── Analytics ─────────────────────────────────────────────────────────────────
// Fire-and-forget. Swallows all errors — never affects user experience.
function fireEvent(name) {
    // Not even an anonymous count from a device that answered under 13 and
    // is signed out (Route B: nothing is collected about a child).
    if (_ageGated() && !localStorage.getItem('streakfit_token')) return;
    fetch('/api/events', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event: name })
    }).catch(function () {});
}

// ── API wrapper ───────────────────────────────────────────────────────────────

// Goes up each time the signed-in account changes on this page. A reply to a
// request made for the previous account is dropped, never shown to, or acted
// on for, the next one.
var _accountEpoch = 0;

async function api(path, method, body) {
    var epoch = _accountEpoch;
    method = method || 'GET';
    var token = localStorage.getItem('streakfit_token');
    // R-2: an account screen whose token is gone (dropped in another tab) on
    // a flagged device goes to Log In instead of failing silently.
    if (!token && _dropStaleAccountView()) return null;
    var headers = { 'Content-Type': 'application/json' };
    if (token) headers['Authorization'] = 'Bearer ' + token;

    var opts = { method: method, headers: headers };
    if (body) opts.body = JSON.stringify(body);

    var res;
    try {
        res = await fetch(path, opts);
    } catch (err) {
        if (epoch !== _accountEpoch) return null;
        return { status: 0, data: { error: 'Network error. Check your connection.' } };
    }
    if (epoch !== _accountEpoch) return null;

    // Authenticated request received 401 — token has expired
    //
    // Resets account state for the same reason logout does, and this path
    // matters more: an expiry is involuntary and happens to everybody, where
    // pressing Log out is a choice. Without it a session could lapse, someone
    // else could sign in on the same device, and the previous account's
    // identity and block list would still be in memory to render from.
    if (res.status === 401 && token) {
        _resetAccountState();
        localStorage.removeItem('streakfit_token');
        showView('auth');
        setError('login-error', 'Session expired. Please log in again.');
        return null;
    }

    // Not every response is JSON, and the ones that are not are exactly the
    // ones that arrive when something has gone wrong: a platform 502, a
    // gateway timeout, a proxy error page. Unguarded, res.json() rejects,
    // nothing catches it — the try above only wraps the fetch itself — and the
    // caller gets an unhandled rejection. That is the same failure shape as
    // the Side Quest regression: a button that silently does nothing.
    var data;
    try {
        data = await res.json();
    } catch (err) {
        data = {
            error: res.status >= 500
                ? 'Something went wrong at our end. Try again in a moment.'
                : 'That did not go through. Try again in a moment.'
        };
    }
    // Again: the body can arrive long after the headers did.
    if (epoch !== _accountEpoch) return null;
    if (data && data.refresh_required) _showRefreshPrompt(data.message);
    // The age policy (server-enforced; this only explains a refusal).
    if (res.status === 403 && data && token) {
        if (data.error === 'account_locked') openLockedAccount(data.message);
        else if (data.error === 'capability_denied' && data.age_required) openAgeQuestion();
    }
    return { status: res.status, data: data };
}

// ── View helpers ──────────────────────────────────────────────────────────────


// ── Panes ─────────────────────────────────────────────────────────────────────
//
// Three sections of one page, switched with a data attribute the stylesheet
// reads. Nothing is unmounted: five separate render paths write into these
// regions in a single pass and several of them never run a second time, so
// removing a section from the DOM is how you end up with a Journey card that
// can never come back. The problem worth solving was scroll length — the home
// screen measured 2,800-3,200px at phone width, with the mission card alone
// accounting for half of it — and display:none solves that without touching
// anything else.
//
// Team is deliberately NOT a permanent tab. It appears once the person
// actually has a team; before that there is one quiet row at the foot of
// Progress. A standing tab labelled Team is a daily nudge at someone who has
// chosen not to use it, and the solo experience is meant to be whole on its
// own rather than a version of the app with a gap in it.

function showPane(name) {
    var main = document.querySelector('main.container');
    if (!main) return;
    if (name === 'team' && document.getElementById('pane-nav-team').hidden) name = 'progress';
    main.dataset.pane = name;
    var buttons = document.querySelectorAll('.pane-nav-btn');
    for (var i = 0; i < buttons.length; i++) {
        var on = buttons[i].dataset.paneTarget === name;
        buttons[i].classList.toggle('is-active', on);
        if (on) { buttons[i].setAttribute('aria-current', 'page'); }
        else { buttons[i].removeAttribute('aria-current'); }
    }
    window.scrollTo(0, 0);
}

// Called whenever the teams list is known. A person who leaves their last team
// gets the tab back off them, and lands on Progress rather than on a pane that
// has just stopped existing.
function updateTeamPaneVisibility(teamCount) {
    var tab = document.getElementById('pane-nav-team');
    var invite = document.getElementById('solo-team-invite');
    if (!tab) return;
    var has = teamCount > 0;
    tab.hidden = !has;
    if (invite) invite.hidden = has || isGuest;
    var main = document.querySelector('main.container');
    if (!has && main && main.dataset.pane === 'team') showPane('progress');
}

document.addEventListener('click', function (e) {
    var btn = e.target.closest && e.target.closest('.pane-nav-btn');
    if (btn) showPane(btn.dataset.paneTarget);
    // Asking for it is what makes the tab appear. Until then the Team pane is
    // reachable but not advertised — the difference between available and
    // suggested, which is the whole point of keeping it conditional.
    var invite = e.target.closest && e.target.closest('#solo-team-invite-btn');
    if (invite) {
        var teamTab = document.getElementById('pane-nav-team');
        if (teamTab) teamTab.hidden = false;
        showPane('team');
    }
});

function showView(name) {
    document.getElementById('auth-view').hidden      = (name !== 'auth');
    document.getElementById('dashboard-view').hidden = (name !== 'dashboard');
    // Rickie lives on the dashboard. He has no business on the sign-up form,
    // where the only thing that matters is the two fields in front of you.
    if (name === 'dashboard' && window.RickieRoam) window.RickieRoam.mount();
    if (name === 'dashboard') _syncRickieAnim();
}

// ── Rickie, animated (static/rickie-anim.js) ────────────────────────────────
// The home avatar breathes and blinks; a full mission (the streak kept for
// the day) makes him hop with streak confetti. Off and Minimal keep the still
// picture, and so does prefers-reduced-motion (rickie-anim.js checks it). To
// back it all out, set RICKIE_ANIM_ENABLED = false in rickie-anim.js, or
// localStorage rickie_anim = 'off' on one device.
var _rickieAnimFace = null;

function _syncRickieAnim() {
    var A = window.RickieAnim;
    if (!A || !A.enabled()) return;
    if (!_rickieAnimFace) _rickieAnimFace = A.attachFace(document.getElementById('today-rickie'));
    if (!_rickieAnimFace) return;
    if (_rickieNeutral()) A.stopIdle(_rickieAnimFace);
    else A.startIdle(_rickieAnimFace);
}

// On a phone the fifth tap is usually made with the home avatar scrolled out
// of view (measured at 390x844: the page sits ~270px down), so a hop up there
// would play to nobody. Then the streak confetti comes from the roaming Rickie
// if he is on screen, and the avatar keeps its hop for when it is next
// scrolled into view, within half a minute; after that the moment has passed.
var RICKIE_CELEBRATE_WAIT_MS = 30000;

function _rickieAnimCelebrate() {
    var A = window.RickieAnim;
    if (!A || _rickieNeutral()) return;
    _syncRickieAnim();
    var face = _rickieAnimFace;
    if (face && _onScreen(face)) {
        A.celebrate(face);
        return;
    }
    var roamer = document.querySelector('.rickie-roam:not(.rickie-roam-hidden)');
    if (roamer && _onScreen(roamer) && A.moving()) A.confetti(roamer, 16);
    if (!face || !window.IntersectionObserver || !A.moving()) return;
    var until = Date.now() + RICKIE_CELEBRATE_WAIT_MS;
    var io = new IntersectionObserver(function (entries) {
        if (!entries.some(function (e) { return e.isIntersecting; })) return;
        io.disconnect();
        if (Date.now() < until && !_rickieNeutral()) A.celebrate(face);
    });
    io.observe(face);
    setTimeout(function () { io.disconnect(); }, RICKIE_CELEBRATE_WAIT_MS);
}

function _onScreen(el) {
    var r = el.getBoundingClientRect();
    return r.width > 0 && r.bottom > 0 && r.top < window.innerHeight;
}

// ── Settings menu ─────────────────────────────────────────────────────────────
// Houses the controls that used to crowd the header (difficulty, Rickie mode,
// theme, logout). Every control keeps its original id + handler — this only
// moves them behind a single gear so the home screen leads with the mission,
// not with configuration.
function toggleSettings(forceOpen) {
    var menu = document.getElementById('settings-menu');
    var btn = document.getElementById('settings-toggle');
    if (!menu || !btn) return;
    var open = (typeof forceOpen === 'boolean') ? forceOpen : menu.hidden;
    menu.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    btn.classList.toggle('active', open);
}

// Close the settings menu on any outside click / Escape.
document.addEventListener('click', function (e) {
    var menu = document.getElementById('settings-menu');
    if (!menu || menu.hidden) return;
    var wrap = e.target.closest('#settings-menu, #settings-toggle');
    if (!wrap) toggleSettings(false);
});
document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') toggleSettings(false);
});

function showTab(name) {
    var gated = name === 'register' && _ageGated();
    document.getElementById('login-form').hidden    = (name !== 'login');
    // A device that answered under 13 is offered Kids mode where sign-up was.
    document.getElementById('register-form').hidden = (name !== 'register') || gated;
    if (gated) _showKidsModeOffer(); else _hideKidsModeOffer();
    document.getElementById('tab-login').classList.toggle('active',    name === 'login');
    document.getElementById('tab-register').classList.toggle('active', name === 'register');
    clearErrors();
}

function setError(id, msg) {
    var el = document.getElementById(id);
    if (el) el.textContent = msg;
}

function clearErrors() {
    ['login-error', 'register-error', 'create-error'].forEach(function (id) {
        setError(id, '');
    });
}

// ── Guest Mode ────────────────────────────────────────────────────────────────

function handleGuestMode() {
    if (_ageGated()) {
        // This device answered under 13: its no-account mode is Kids mode,
        // which sends nothing (the guest peek counts anonymous events).
        openKidsMode();
        return;
    }
    isGuest = true;
    _syncRickiePresence();    // guests are always 'full'
    guestCompleted = new Set();
    guestCompleteFired = false;
    applyTheme('game');
    setGuestUI(true);
    fireEvent('guest_start');
    loadDailyExercises();
    loadTeams();
    showView('dashboard');
}

// Leaving guest mode with intent. handleExitGuest drops you on the LOGIN tab,
// which is the wrong one for somebody who has just decided to start.
function handleGuestSignup() {
    _leaveGuestSession();
    setGuestUI(false);
    clearErrors();
    showTab('register');
    showView('auth');
}

// Leaving guest mode clears everything the guest session personalised, not
// just the three guest flags: the guest-pool greeting, the cached done line
// and queued Rickie toasts all used to follow the person into their new
// account (R1 D25). The one thing kept is an invite code they arrived with,
// which is about where they are going, not about the guest session.
function _leaveGuestSession() {
    var invite = _pendingJoinCode;
    _resetAccountState();
    _pendingJoinCode = invite;
}

function handleExitGuest() {
    _leaveGuestSession();
    setGuestUI(false);
    clearErrors();
    showTab('login');
    showView('auth');
}

function setGuestUI(guest) {
    var guestBanner = document.getElementById('guest-mode-banner');
    if (guestBanner) guestBanner.hidden = !guest;

    // Difficulty + Rickie mode are registered-only prefs — hide their whole
    // settings rows for guests (theme + Exit stay available).
    var skillRow = document.getElementById('settings-row-skill');
    if (skillRow) skillRow.hidden = guest;

    var rickieRow = document.getElementById('settings-row-rickie');
    if (rickieRow) rickieRow.hidden = guest;
    // Both help lines describe that registered-only row (the roaming hint
    // points at "Rickie -> Off"), so they go with it.
    ['rickie-mode-help', 'rickie-roam-help'].forEach(function (id) {
        var help = document.getElementById(id);
        if (help) help.hidden = guest;
    });

    // Coach memory is per-account server state — guests have none, so hide it.
    var forgetRow = document.getElementById('settings-row-forget');
    if (forgetRow) forgetRow.hidden = guest;

    // Same reason: a display name is stored on the account. Hide the help line
    // with it, or a guest gets a stray sentence about a control that is gone.
    var nameRow = document.getElementById('settings-row-name');
    if (nameRow) nameRow.hidden = guest;
    var nameHelp = document.getElementById('display-name-help');
    if (nameHelp) nameHelp.hidden = guest;

    // "Download my data" and "Delete my account" were offered to guests, who
    // have neither. An independent reviewer found the download returning
    // "Couldn't get it." and the delete button doing nothing at all — no
    // modal, no message, not even a console error. Both are account
    // operations; a guest has no account for them to operate on.
    var dataRow = document.getElementById('settings-row-yourdata');
    if (dataRow) dataRow.hidden = guest;
    var deleteRow = document.getElementById('settings-row-delete');
    if (deleteRow) deleteRow.hidden = guest;

    var sideQuests = document.getElementById('side-quests-section');
    if (sideQuests) sideQuests.hidden = guest;

    var coachBtn = document.getElementById('coach-ask-btn');
    if (coachBtn) coachBtn.hidden = guest || !_askRickieAllowed();

    var logoutBtn = document.getElementById('btn-logout');
    if (logoutBtn) {
        logoutBtn.textContent = guest ? 'Exit' : 'Log Out';
        logoutBtn.onclick = guest ? handleExitGuest : handleLogout;
    }
}

// "Forget our conversations" — permanently clear Rickie's memory of this user
// (recent turns + Coach Notes). Guarded by a confirm; destructive and final.
async function handleForgetCoach() {
    if (!localStorage.getItem('streakfit_token')) return;
    if (!window.confirm(
        "Forget everything Rickie remembers about your conversations? This can't be undone."
    )) return;

    var btn = document.getElementById('btn-forget-coach');
    if (btn) { btn.disabled = true; btn.textContent = 'Forgetting…'; }

    var result = await api('/api/coach/memory', 'DELETE');
    if (!btn) return;
    btn.disabled = false;
    if (result && result.status === 200) {
        btn.textContent = 'Forgotten ✓';
    } else {
        btn.textContent = 'Try again';
    }
    setTimeout(function () { btn.textContent = 'Forget our conversations'; }, 2500);
}

// ── Auth ──────────────────────────────────────────────────────────────────────

async function handleLogin(event) {
    event.preventDefault();
    setError('login-error', '');

    var username = document.getElementById('login-username').value.trim();
    var password = document.getElementById('login-password').value;

    var result = await api('/api/login', 'POST', { username: username, password: password });
    if (!result) return;

    if (result.status === 200) {
        localStorage.setItem('streakfit_token', result.data.access_token);
        _markAdultHere(true);       // a password was typed in this tab (review B-2)
        var gatedNote = document.getElementById('login-gated-note');
        if (gatedNote) gatedNote.hidden = true;
        document.getElementById('login-form').reset();
        await loadDashboard();
        showView('dashboard');
    } else {
        setError('login-error', result.data.error || 'Login failed.');
    }
}

async function handleRegister(event) {
    event.preventDefault();
    setError('register-error', '');

    var username = document.getElementById('reg-username').value.trim();
    var password = document.getElementById('reg-password').value;
    var birth = _readBirthSelects('reg-birth-month', 'reg-birth-year');
    if (!birth) {
        setError('register-error', AGE_COPY.chooseBoth);
        return;
    }
    if (_ageGated() || _isUnder13(birth)) {
        // Under 13: the chosen username and password never leave the device.
        // The server applies the same rule to anything that reaches it.
        _enterKidsModeOffer();
        return;
    }

    var result = await api('/api/register', 'POST', {
        username: username, password: password,
        birth_month: birth.month, birth_year: birth.year
    });
    if (!result) return;

    if (result.data && result.data.kids_mode === true) {
        // The server's answer for under 13 (when this device's clock and the
        // server's disagree near a birthday): no account, the Kids mode offer.
        _enterKidsModeOffer(result.data.message);
        return;
    }

    if (result.status === 201) {
        var loginResult = await api('/api/login', 'POST', { username: username, password: password });
        if (loginResult && loginResult.status === 200) {
            localStorage.setItem('streakfit_token', loginResult.data.access_token);
            document.getElementById('register-form').reset();
            await loadDashboard();
            showView('dashboard');
        } else {
            showTab('login');
            setError('login-error', 'Account created. Please log in.');
        }
    } else {
        setError('register-error', result.data.error || 'Registration failed.');
    }
}

// EVERY piece of account-scoped state, in one place.
//
// Logout used to clear the token, `isGuest` and `guestCompleted`, and leave
// the rest of this module populated. Dropping the token stops the SERVER
// answering for the previous account, which is the important half — but the
// browser kept rendering from what it already had until a fresh fetch landed,
// so the next person to sign in on the same device could briefly see the
// previous account's identity.
//
// `blockedUserIds` is the one that made this more than cosmetic. It is a
// private moderation record — who YOU have blocked — and it drives the
// Block/Unblock state on every roster row. Carried across a sign-out it would
// render one account's blocking decisions inside another account's session.
//
// Anything account-scoped added later belongs here. The test that guards this
// asserts the list is complete rather than that these particular names are
// cleared, so a new global with no reset fails it.
function _resetAccountState() {
    _accountEpoch++;
    currentUser = null;
    blockedUserIds = [];
    document.body.classList.remove('rickie-off');

    isGuest = false;
    guestCompleted = new Set();
    guestCompleteFired = false;
    currentMissionDate = null;
    guestMissionDate = null;
    _dayNotice = null;
    _dayLeftMs = 0;
    _dayRefreshBackoff = 0;
    _dayRefreshNotBefore = 0;
    if (_dayEndTimer) { clearTimeout(_dayEndTimer); _dayEndTimer = null; }
    _pendingJoinCode = null;

    // Personalised copy: greeting lines are chosen for a specific person.
    _cachedGreetingLine = null;
    _cachedDoneLine = null;
    _lastRickieLineByPool = {};

    // Team panel: roster, creator powers, and the painted thread.
    // Closed and emptied: after an expiry it stayed open over Log In.
    closeTeamPanel();
    if (_teamPanelOverlay) _teamPanelOverlay.innerHTML = '';
    _teamPanelIsCreator = false;
    _teamPanelChatPane = null;
    _teamPanelMembers = [];
    _teamThreadPainted = false;

    // Photo composer: which filters are unlocked is bought with acorns, so it
    // is as account-specific as the acorns are.
    _closePhotoComposer();
    _photoFilters = [];
    _composerImage = null;
    _composerOverlay = null;
    _overlayImageCache = {};
    _pendingFilterKey = null;

    // Memory Book: the last person's history was one tap on › away for the
    // next person to sign in (audit 2026-12-22).
    closeMemoryBook();
    _mbData = null;
    _mbPageIndex = 0;
    if (_mbOverlay) document.getElementById('mb-page-content').innerHTML = '';

    // The conversation with Rickie, on the page and in the history sent with
    // the next question.
    if (_coachPanel) _coachPanel.remove();
    _coachPanel = null;
    _coachThread = null;
    _coachInput = null;
    _coachSendBtn = null;
    _coachHistory = [];
    _coachSession = null;
    _coachLateAskedAt = 0;
    _coachOpenerShown = false;

    // Decisions and appeals about the last account.
    var modPanel = document.getElementById('moderation-panel');
    if (modPanel) { modPanel.hidden = true; modPanel.innerHTML = ''; }
    var modBtn = document.getElementById('btn-moderation-decisions');
    if (modBtn) modBtn.setAttribute('aria-expanded', 'false');
    var modRow = document.getElementById('settings-row-moderation');
    if (modRow) modRow.hidden = true;

    // The name field and what was said about it. A refused name can carry the
    // 988 line, which is nobody else's to see.
    var nameInput = document.getElementById('display-name-input');
    if (nameInput) nameInput.value = '';
    var nameHelp = document.getElementById('display-name-help');
    if (nameHelp) { nameHelp.textContent = ''; nameHelp.classList.remove('settings-help-error'); }
    var nameSaved = document.getElementById('display-name-saved');
    if (nameSaved) { nameSaved.textContent = ''; nameSaved.classList.remove('is-visible', 'is-error'); }
    var nameBtn = document.getElementById('display-name-save');
    if (nameBtn) { nameBtn.disabled = false; nameBtn.textContent = 'Save'; }

    // Pending UI timers, so nothing from the old session fires into the new.
    if (_displayNameSavedTimer) { clearTimeout(_displayNameSavedTimer); _displayNameSavedTimer = null; }
    if (_rickieReactionHideTimer) { clearTimeout(_rickieReactionHideTimer); _rickieReactionHideTimer = null; }
    if (_rickieReactionRemoveTimer) { clearTimeout(_rickieReactionRemoveTimer); _rickieReactionRemoveTimer = null; }
    _rickieToastQueue = [];
    // With its timers cleared, a toast on screen would never hide, and the
    // player would believe it was still busy and play nothing again. Leaving
    // guest mode mid-toast did exactly that (RC-B1 W1 review); so would
    // logging out mid-toast.
    _rickieToastPlaying = false;
    var toastEl = document.getElementById('rickie-reaction');
    if (toastEl) { toastEl.hidden = true; toastEl.classList.remove('leaving', 'celebrate'); }
}


function handleLogout() {
    _resetAccountState();
    localStorage.removeItem('streakfit_token');
    _markAdultHere(false);
    clearErrors();
    showTab('login');
    showView('auth');
}

// ── Dashboard ─────────────────────────────────────────────────────────────────

async function loadDashboard() {
    await loadUserPreferences();
    if (currentUser && currentUser.account_locked) {
        openLockedAccount(currentUser.account_locked_message);
        return;
    }
    if (currentUser && currentUser.age_required) openAgeQuestion();
    await loadDailyExercises();
    await loadChallenges();
    checkRetentionPrompts();
    await loadTeams();
}

async function loadUserPreferences() {
    var result = await api('/api/me');
    if (!result || result.status !== 200) return;
    currentUser = result.data;
    refreshModerationVisibility();
    applyTheme(result.data.display_mode);
    var sel = document.getElementById('skill-level-select');
    if (sel && result.data.skill_level) sel.value = result.data.skill_level;
    var rickieSel = document.getElementById('rickie-mode-select');
    if (rickieSel && result.data.rickie_mode) rickieSel.value = result.data.rickie_mode;
    _syncRickiePresence();
    _syncDisplayNameField();
}

// The field shows what the USER set, which is not the same as what Rickie
// actually calls them: an unset name falls back to the username only when the
// username already looks like a name. Showing the fallback in the box would
// make a blank field look filled in, and then clearing it would look broken.
function _syncDisplayNameField() {
    var input = document.getElementById('display-name-input');
    if (!input || !currentUser) return;
    input.value = currentUser.display_name || '';
    var help = document.getElementById('display-name-help');
    if (!help) return;
    var calls = currentUser.rickie_calls_you;
    if (currentUser.name_hidden_from_team) {
        help.textContent = "Your team doesn't see this name; they see a neutral label. You can pick another one here.";
    } else if (_rickieOff()) {
        // No Rickie to call them anything. What the name still does.
        help.textContent = 'Not your login. Teammates see this if you join a team.';
    } else if (!calls) {
        help.textContent = "Not your login. Rickie isn't using a name for you.";
    } else if (!currentUser.display_name && calls === currentUser.username) {
        // The fallback IS the login, so "Not your login" contradicted the very
        // next clause. Say what is actually happening instead.
        help.textContent = 'Rickie is using your username, "' + calls
            + '". Type something here if you would rather he used that.';
    } else {
        help.textContent = 'Not your login. Rickie calls you "' + calls + '".';
    }
}

var THEME_COLORS = { game: '#4338ca', bright: '#0891b2', classic: '#4f46e5' };

function applyTheme(mode) {
    mode = mode || 'game';
    var body = document.body;
    body.className = body.className.replace(/\btheme-\w+\b/g, '').trim();
    body.classList.add('theme-' + mode);

    // Keep browser chrome and PWA status bar in sync with the active theme
    var metaTheme = document.getElementById('meta-theme-color');
    if (metaTheme) metaTheme.content = THEME_COLORS[mode] || '#4338ca';

    document.querySelectorAll('.theme-btn').forEach(function (btn) {
        btn.classList.toggle('active', btn.dataset.mode === mode);
    });
}

async function handleDisplayModeChange(mode) {
    applyTheme(mode); // instant feedback — no waiting for API
    var result = await api('/api/me', 'PATCH', { display_mode: mode });
    if (!result || result.status !== 200) {
        // Server rejected it — reload preferences to restore correct state
        await loadUserPreferences();
    }
}

// Pressed by the Save button. Reads the field itself rather than taking a
// value, so there is exactly one place the current text comes from.
function handleDisplayNameSave() {
    var input = document.getElementById('display-name-input');
    if (!input) return;
    return handleDisplayNameChange(input.value);
}


function _showDisplayNameSaved(message, isError, keep) {
    var el = document.getElementById('display-name-saved');
    if (!el) return;
    el.textContent = message;
    el.classList.toggle('is-error', !!isError);
    el.classList.add('is-visible');
    if (_displayNameSavedTimer) clearTimeout(_displayNameSavedTimer);
    // Errors stay until the next attempt; a success message that lingers is
    // indistinguishable from one left over from the previous edit.
    if (!isError && !keep) {
        _displayNameSavedTimer = setTimeout(function () {
            el.classList.remove('is-visible');
        }, 4000);
    }
}
var _displayNameSavedTimer = null;


// Set, change, or clear. An empty box is a deliberate choice, not a no-op:
// it clears the stored name and Rickie goes back to using none.
//
// SAYS SO WHEN IT WORKS. The old version only spoke up on failure, so a save
// that never left the browser and a save that succeeded looked exactly the
// same — which is how a name could be typed, discarded, and believed saved.
async function handleDisplayNameChange(value) {
    var input = document.getElementById('display-name-input');
    var help = document.getElementById('display-name-help');
    var btn = document.getElementById('display-name-save');
    if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; }
    var result = await api('/api/me', 'PATCH', { display_name: value });
    if (!result) return;                   // for the previous account
    if (btn) { btn.disabled = false; btn.textContent = 'Save'; }
    if (result.status !== 200) {
        // Say what was wrong and put the box back to the stored value, rather
        // than leaving a rejected string sitting there looking saved.
        if (help) {
            help.textContent = (result.data && result.data.error)
                || "That name didn't work — try a shorter one.";
            help.classList.add('settings-help-error');
        }
        if (input && currentUser) input.value = currentUser.display_name || '';
        _showDisplayNameSaved((result.data && result.data.error)
            || "That name didn't work — try a shorter one.", true);
        return;
    }
    if (help) help.classList.remove('settings-help-error');
    currentUser = Object.assign(currentUser || {}, result.data);
    _syncDisplayNameField();
    if (result.data.crisis_line) {
        // Saved, and nobody else is shown it. Stays until the next save.
        _showDisplayNameSaved("Saved. Teammates won't see this name. " + result.data.crisis_line, false, true);
        return;
    }
    // The cleared case gets its own words. "Saved" over an empty box reads as
    // though nothing happened, when in fact a name was deliberately removed.
    _showDisplayNameSaved(_rickieOff()
        ? (currentUser.display_name ? 'Saved.' : 'Cleared — teammates see a neutral label.')
        : currentUser.display_name
        ? 'Saved — Rickie and your teammates will use "' + currentUser.display_name + '".'
        : 'Cleared — Rickie won\'t use a name, and teammates see a neutral label.',
        false);
}

async function handleRickieModeChange(mode) {
    var result = await api('/api/me', 'PATCH', { rickie_mode: mode });
    if (!result) return;
    // Reload either way — on failure, reverts the select to server value.
    // loadDailyExercises() refetches the full /api/me (with xp/level fields
    // the PATCH response doesn't include) and re-renders the Journey card,
    // so the new mode's effects show up immediately without a page refresh.
    await loadDailyExercises();
    _updateRickieMoodBadge();
    _syncRickiePresence();
    _syncDisplayNameField();
}

// The mission is the heart of the app — never let it fail silently. Mirrors
// the Teams error+retry pattern (shared classes, so no new CSS) so a failed or
// dropped /api/daily shows a real message and a Retry, instead of a blank card
// or a spinner that never resolves.
function _renderMissionError(listEl) {
    listEl.innerHTML = '';
    var wrap = document.createElement('div');
    wrap.className = 'teams-error-state mission-error-state';
    var msg = document.createElement('p');
    msg.className = 'error';
    msg.textContent = "Couldn't load today's mission — try again in a moment.";
    var retry = document.createElement('button');
    retry.className = 'btn-primary teams-retry-btn';
    retry.textContent = 'Retry';
    retry.onclick = loadDailyExercises;
    wrap.appendChild(msg);
    wrap.appendChild(retry);
    listEl.appendChild(wrap);
}

// ── The mission day on screen ────────────────────────────────────────────────
// The server decides what day it is; the page only remembers which day it is
// showing and when that day ends, so it can fetch the new one instead of
// sitting on yesterday's mission (D50). Correctness never depends on the
// device clock: a write for an ended day is refused by the server either way.
function _monoNow() {
    return (window.performance && performance.now) ? performance.now() : Date.now();
}

// The subtitle names the day of the mission actually on screen, and the moment
// it really refreshes. It used to print the DEVICE's date and "Refreshes
// tomorrow": the mission day is the server's (UTC until Step 2), so in UTC-5
// the mission changed at 7 PM the same evening while the label still promised
// tomorrow, and after 7 PM it named Sunday over Monday's mission. In UTC+14 it
// named Monday over Sunday's. Both facts come from the server's response; the
// device clock only places the refresh in the person's own local time.
function missionDayLabels(daily, nowMs) {
    var day = null;
    var iso = daily && (daily.mission_date || daily.date);
    if (iso && /^\d{4}-\d{2}-\d{2}$/.test(iso)) {
        // Noon UTC, formatted in UTC: the calendar date itself, never shifted by the device's zone.
        day = new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US',
            { weekday: 'long', month: 'short', day: 'numeric', timeZone: 'UTC' });
    }
    if (!day) {
        day = new Date(nowMs).toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric' });
    }
    var refresh = 'Refreshes tomorrow';
    var left = daily && daily.day_ends_in_s;
    if (typeof left === 'number' && left > 0) {
        var at = new Date(nowMs + left * 1000);
        // Non-breaking inside the time: on a 390px phone "7:00 / PM" split across lines.
        var time = at.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }).replace(/\s/g, '\u00a0');
        var sameLocalDay = at.toDateString() === new Date(nowMs).toDateString();
        refresh = 'New mission ' + (sameLocalDay ? 'at ' : 'tomorrow at ') + time;
    }
    return { day: day, refresh: refresh };
}

function _rememberMissionDay(daily) {
    var prev = currentMissionDate;
    currentMissionDate = daily.mission_date || daily.date || null;
    // The only place the page decides a new day has begun: the server's
    // mission date actually changed.
    if (prev && currentMissionDate && prev !== currentMissionDate) {
        _dayNotice = _dayNotice || "A new day has started. Here's today's mission.";
        _dayRefreshBackoff = 0;
        _dayRefreshNotBefore = 0;
    }
    _dayLeftMs = (typeof daily.day_ends_in_s === 'number' && daily.day_ends_in_s > 0)
        ? daily.day_ends_in_s * 1000 : 0;
    _dayLoadedMono = _monoNow();
    _dayLoadedWall = Date.now();
    if (_dayEndTimer) { clearTimeout(_dayEndTimer); _dayEndTimer = null; }
    if (_dayLeftMs) {
        // A little after the server's day ends, so it has certainly moved on.
        _dayEndTimer = setTimeout(_checkMissionDay, Math.min(_dayLeftMs + 2000, 2147483647));
    }
}

function _missionDayMayHaveEnded() {
    if (!_dayLeftMs) return false;
    // Time passed since the server said how much was left: the monotonic
    // clock, or -- if the device slept and that clock paused -- the wall
    // clock's own difference. Both are differences, so a device that is
    // simply set to the wrong time does not matter.
    var elapsed = Math.max(_monoNow() - _dayLoadedMono, Date.now() - _dayLoadedWall);
    return elapsed >= _dayLeftMs;
}

function _checkMissionDay() {
    if (!currentMissionDate || !document.getElementById('daily-exercises-list')) return;
    if (!_missionDayMayHaveEnded()) return;
    var now = _monoNow();
    if (now < _dayRefreshNotBefore) {
        // Refreshed recently and found the same day: wait, don't hammer.
        if (_dayEndTimer) clearTimeout(_dayEndTimer);
        _dayEndTimer = setTimeout(_checkMissionDay, _dayRefreshNotBefore - now + 100);
        return;
    }
    // Bounded: 30 s, 1 min, 2 min ... up to 30 min between refreshes that keep
    // finding the same day. Reset the moment the day really changes.
    _dayRefreshBackoff = _dayRefreshBackoff ? Math.min(_dayRefreshBackoff * 2, 1800000) : 30000;
    _dayRefreshNotBefore = now + _dayRefreshBackoff;
    loadDailyExercises();
}

document.addEventListener('visibilitychange', function () {
    if (!document.hidden) _checkMissionDay();
});
window.addEventListener('focus', _checkMissionDay);
window.addEventListener('pageshow', _checkMissionDay);
window.addEventListener('online', _checkMissionDay);

// A response that says this page's code is out of date (a write that does not
// name its mission day, from a page loaded before an update). Nothing was
// saved; offer the reload that fixes it.
function _showRefreshPrompt(message) {
    if (document.getElementById('refresh-required')) return;
    var bar = document.createElement('div');
    bar.id = 'refresh-required';
    bar.className = 'refresh-required';
    bar.setAttribute('role', 'alert');
    bar.style.cssText = 'position:sticky;top:0;z-index:1000;display:flex;gap:12px;'
        + 'align-items:center;justify-content:space-between;padding:12px 16px;'
        + 'background:#fff3cd;color:#3d3000;';
    var text = document.createElement('p');
    text.style.margin = '0';
    text.textContent = message || 'StreakFit has been updated. Refresh to continue.';
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = 'Refresh';
    btn.style.minHeight = '44px';
    btn.addEventListener('click', function () { window.location.reload(); });
    bar.appendChild(text);
    bar.appendChild(btn);
    document.body.insertBefore(bar, document.body.firstChild);
}

function _renderDayNotice(list) {
    if (!_dayNotice || !list) return;
    var note = document.createElement('p');
    note.className = 'daily-day-notice';
    note.setAttribute('role', 'status');
    note.textContent = _dayNotice;
    list.insertBefore(note, list.firstChild);
    _dayNotice = null;
}

function _renderSkillNote(select, text) {
    if (!select || !select.parentNode) return;
    var note = document.getElementById('daily-skill-note');
    if (!note) {
        note = document.createElement('p');
        note.id = 'daily-skill-note';
        note.className = 'daily-skill-note';
        select.parentNode.insertBefore(note, select.nextSibling);
    }
    note.hidden = !text;
    note.textContent = text || '';
}

// What the server said about a write for a day that has ended, or for a
// mission that changed (another device eased it). Shown on the next render,
// which this triggers; never "something went wrong", because nothing did.
async function _showCurrentMission(data) {
    _dayNotice = (data && data.message) || "Here's today's mission.";
    await loadDailyExercises();
}

async function loadDailyExercises() {
    var list = document.getElementById('daily-exercises-list');
    list.innerHTML = '';

    // Show spinner while loading
    var spinner = document.createElement('div');
    spinner.className = 'state-loading';
    spinner.innerHTML = _rickieOff()
        ? '<div class="spinner"></div><p>Getting today\'s mission ready…</p>'
        : '<div class="spinner"></div><p>Rickie\'s getting today\'s mission ready…</p>';
    list.appendChild(spinner);

    var daily;

    if (isGuest) {
        var guestRes;
        try {
            guestRes = await fetch('/api/demo/daily');
        } catch (e) {
            _renderMissionError(list);
            return;
        }
        if (!guestRes.ok) { _renderMissionError(list); return; }
        daily = await guestRes.json();
        // A new day: yesterday's ticks belong to yesterday's five.
        if (guestMissionDate !== daily.mission_date) {
            guestCompleted = new Set();
            guestCompleteFired = false;
            guestMissionDate = daily.mission_date;
        }
        var guestToday = new Set(daily.exercises.map(function (ex) { return ex.key; }));
        guestCompleted.forEach(function (k) { if (!guestToday.has(k)) guestCompleted.delete(k); });
        daily.exercises = daily.exercises.map(function (ex) {
            return Object.assign({}, ex, { completed: guestCompleted.has(ex.key) });
        });
        daily.completed_count = guestCompleted.size;
        list.innerHTML = '';
    } else {
        var [result, meResult] = await Promise.all([api('/api/daily'), api('/api/me')]);
        if (meResult && meResult.status === 200) currentUser = meResult.data;
        if (!result) { _renderMissionError(list); return; }
        list.innerHTML = '';
        if (result.status !== 200) { _renderMissionError(list); return; }
        daily = result.data;
    }

    _rememberMissionDay(daily);
    _renderDayNotice(list);

    // Baseline Rickie expression for this load — overridden moment-to-moment
    // by mission-complete/Brain Boost reactions, then recomputed back to this
    // baseline the next time loadDailyExercises runs (e.g. 480ms after a
    // completion), the same way the reaction toast is itself transient.
    if (isGuest) {
        currentRickieExpression = getRickieExpression({ type: 'guest_mode' });
    } else if (daily.rise_again) {
        currentRickieExpression = getRickieExpression({ type: 'returning_user' });
    } else if (Date.now() < _expressionHoldUntil) {
        // A celebration set his face moments ago. This re-render runs 480ms
        // after a completion, and resetting here is why the whole expression
        // language was effectively invisible: Rickie went happy and then
        // straight back to neutral before anyone could see it.
        /* keep what the celebration set */
    } else if (daily.completed_count >= 5) {
        // Finished today. He stays pleased about it for the rest of the day
        // rather than snapping back to a blank stare.
        currentRickieExpression = 'proud';
    } else if ((currentUser && currentUser.current_streak) >= 3) {
        currentRickieExpression = 'happy';
    } else {
        currentRickieExpression = getRickieExpression({ type: 'idle_dashboard' });
    }
    _applyRickieExpression();

    // Sync the skill-level select
    var select = document.getElementById('skill-level-select');
    if (select) select.value = daily.skill_level;
    _renderSkillNote(select, daily.skill_note);

    // Sync the Rickie Mode select — registered users only, currentUser has
    // the field since it's a guest-hidden control anyway.
    var rickieModeSel = document.getElementById('rickie-mode-select');
    if (rickieModeSel && currentUser && currentUser.rickie_mode) {
        rickieModeSel.value = currentUser.rickie_mode;
    }

    // Populate mission subtitle: the mission's day · skill level · when it refreshes
    var dateEl = document.getElementById('daily-mission-date');
    if (dateEl) {
        var tier = daily.mission_skill_level || daily.skill_level;
        var level = tier.charAt(0).toUpperCase() + tier.slice(1);
        var parts = missionDayLabels(daily, Date.now());
        dateEl.textContent = parts.day + ' · ' + level + ' · ' + parts.refresh;
    }

    // Rickie's pre-mission intro line — hidden once the mission is complete,
    // since the post-completion Rickie handoff line takes over from there.
    // Varies by time of day (and by guest vs. registered) instead of a single
    // fixed line every visit — small thing, but it's the difference between
    // software and a companion who's actually there in the moment.
    _renderTodayStrip(daily);

    // Populate streak helper text (below progress bar, hidden when mission complete)
    var helperEl = document.getElementById('daily-streak-helper');
    if (helperEl) {
        if (daily.completed_count < 5) {
            // The today strip above already carries the streak, so this says
            // what is left to do rather than repeating the number a third time.
            helperEl.textContent = 'Five small moves. Any order.';
            helperEl.hidden = false;
        } else {
            helperEl.hidden = true;
        }
    }

    // The streak badge that used to sit in the mission card is gone entirely —
    // the today strip above states the streak once, at the size it deserves.
    // It was being said three times on one screen: badge, helper line, stats
    // row. The markup went with it rather than staying as hidden furniture.

    // Populate stats row (current streak · best streak · total missions)
    var statsRow = document.getElementById('daily-stats-row');
    if (statsRow && currentUser) {
        var cs = currentUser.current_streak || 0;
        var bs = currentUser.best_streak    || 0;
        var tm = currentUser.total_missions || 0;
        // Don't greet a brand-new user with a row of zeros — that reads as
        // "you're behind" on a screen that should feel like a fresh start. The
        // streak helper below the bar carries the message until there's real
        // progress worth showing.
        if (bs > 0 || tm > 0) {
            // Current streak is omitted here — the today strip owns it. What is
            // left is the longer story: the best run so far, and the total.
            document.getElementById('stat-current-streak').textContent =
                '\uD83C\uDFC5 Best: ' + bs + (bs === 1 ? ' day' : ' days');
            document.getElementById('stat-best-streak').textContent =
                '\u2713 ' + tm + (tm === 1 ? ' mission' : ' missions');
            document.getElementById('stat-total-missions').textContent = '';
            // Hide the separator that belonged to the third stat, or the row
            // ends on a stray dot.
            var seps = statsRow.querySelectorAll('.daily-stat-sep');
            if (seps.length > 1) seps[seps.length - 1].hidden = true;
            statsRow.hidden = false;
        } else {
            statsRow.hidden = true;
        }
    }

    renderJourneyCard();

    // Update progress bar
    var pct = (daily.completed_count / 5) * 100;
    var bar = document.getElementById('daily-progress-bar');
    if (bar) {
        bar.style.width = pct + '%';
        if (daily.completed_count === 5) bar.classList.add('complete');
        else bar.classList.remove('complete');
    }

    renderEffortChoice(daily);

    // Update count badge
    var badge = document.getElementById('daily-count-badge');
    if (badge) {
        badge.textContent = daily.completed_count + '/5';
        if (daily.completed_count === 5) {
            // Pop only on the transition into 5/5, not on every re-render while
            // already complete — a small "it's done!" beat, then it settles.
            var wasComplete = badge.classList.contains('badge-complete');
            badge.classList.add('badge-complete');
            if (!wasComplete && !_prefersReducedMotion()) {
                badge.classList.remove('badge-pop');
                void badge.offsetWidth; // restart the animation
                badge.classList.add('badge-pop');
            }
        } else {
            badge.classList.remove('badge-complete', 'badge-pop');
        }
    }

    // Update ARIA
    var track = document.querySelector('.daily-progress-track');
    if (track) track.setAttribute('aria-valuenow', daily.completed_count);

    // All-complete banner + Today's Insight
    if (daily.rise_again && localStorage.getItem('rise_again_dismissed') !== daily.date) {
        var ceremony = document.createElement('div');
        ceremony.className = 'rise-again-ceremony';

        var rAvatar = document.createElement('img');
        rAvatar.className = 'rickie-avatar-sm rise-again-avatar';
        rAvatar.src = RICKIE_EXPRESSION_SVG.neutral;
        rAvatar.alt = '';

        var rEmoji = document.createElement('p');
        rEmoji.className = 'rise-again-emoji';
        rEmoji.textContent = '🌅';

        var rTitle = document.createElement('p');
        rTitle.className = 'rise-again-title';
        rTitle.textContent = 'Rise Again';

        // This is the app's most important anti-guilt moment, so it draws
        // from the "returning" pool — Rickie's voice, never a mention of
        // how long it's been or why.
        var rLine1 = document.createElement('p');
        rLine1.className = 'rise-again-body';
        rLine1.textContent = _rickieOff() ? 'Welcome back.' : _pickRickieLine('returning');

        var rLine2 = document.createElement('p');
        rLine2.className = 'rise-again-body';
        rLine2.textContent = 'That’s what matters.';

        var rBtn = document.createElement('button');
        rBtn.className = 'btn-primary rise-again-btn';
        rBtn.textContent = 'Continue';
        rBtn.addEventListener('click', function () {
            localStorage.setItem('rise_again_dismissed', daily.date);
            list.removeChild(ceremony);
            var nextKey = (daily.exercises.find(function (e) { return !e.completed; }) || {}).key;
            daily.exercises.forEach(function (ex) {
                list.appendChild(renderDailyExercise(ex, ex.key === nextKey));
            });
            var pt = document.getElementById('daily-progress-text');
            if (pt) pt.textContent = daily.completed_count + ' / 5 completed';
        });

        ceremony.appendChild(rAvatar);
        ceremony.appendChild(rEmoji);
        ceremony.appendChild(rTitle);
        ceremony.appendChild(rLine1);
        ceremony.appendChild(rLine2);
        ceremony.appendChild(rBtn);
        list.appendChild(ceremony);
        return;
    }

    // "The next level exists." Shown once per person, dismissible, and never
    // again — it is an offer, and an offer repeated daily is a nag. Nothing in
    // the app changes if it is ignored.
    if (daily.tier_readiness && localStorage.getItem('tier_readiness_seen') !== daily.tier_readiness.next_level) {
        var ready = document.createElement('div');
        ready.className = 'tier-readiness';

        var readyTitle = document.createElement('p');
        readyTitle.className = 'tier-readiness-title';
        readyTitle.textContent = 'Whenever you like';

        var readyBody = document.createElement('p');
        readyBody.className = 'tier-readiness-body';
        readyBody.textContent = daily.tier_readiness.message;

        var readyRow = document.createElement('div');
        readyRow.className = 'tier-readiness-row';

        var readyGo = document.createElement('button');
        readyGo.className = 'btn-primary';
        readyGo.textContent = 'Take a look';
        readyGo.addEventListener('click', function () {
            localStorage.setItem('tier_readiness_seen', daily.tier_readiness.next_level);
            ready.remove();
            toggleSettings(true);
            var sel = document.getElementById('skill-level-select');
            if (sel) { sel.focus(); sel.scrollIntoView({ block: 'center' }); }
        });

        var readyNo = document.createElement('button');
        readyNo.className = 'btn-secondary';
        readyNo.textContent = "I'm happy here";
        readyNo.addEventListener('click', function () {
            localStorage.setItem('tier_readiness_seen', daily.tier_readiness.next_level);
            ready.remove();
        });

        readyRow.appendChild(readyGo);
        readyRow.appendChild(readyNo);
        ready.appendChild(readyTitle);
        ready.appendChild(readyBody);
        ready.appendChild(readyRow);
        list.appendChild(ready);
    }

    if (daily.completed_count === 5) {
        if (isGuest) {
            if (!guestCompleteFired) {
                guestCompleteFired = true;
                fireEvent('guest_complete');
            }
            list.appendChild(renderGuestCompleteBanner());
        } else {
            _showMissionCompleteNotification();

            var bannerStreak = (currentUser && currentUser.current_streak) || 0;

            var banner    = document.createElement('div');
            banner.className = 'daily-complete-banner';

            var bannerEmoji = document.createElement('span');
            bannerEmoji.className = 'complete-emoji';
            bannerEmoji.textContent = '🔥';

            var bannerText  = document.createElement('div');

            var bannerTitle = document.createElement('p');
            bannerTitle.className = 'complete-title';
            bannerTitle.textContent = getStreakBannerCopy(bannerStreak);

            var bannerSub   = document.createElement('p');
            bannerSub.className = 'complete-sub';
            bannerSub.textContent = bannerStreak === 1
                ? 'Come back tomorrow for Day 2.'
                : 'Come back tomorrow to keep it alive.';

            bannerText.appendChild(bannerTitle);
            bannerText.appendChild(bannerSub);
            banner.appendChild(bannerEmoji);
            banner.appendChild(bannerText);
            list.appendChild(banner);
        }

        // Mission → Insight → Rickie: hand the user off to what's next.
        // Varies by context instead of one fixed line every day — a streak
        // of exactly 7 gets its own moment; otherwise a general pick keeps
        // this from feeling identical on the 50th visit as the 1st.
        // Minimal mode drops the personality pick entirely for neutral copy.
        var rickieHandoff = document.createElement('p');
        rickieHandoff.className = 'rickie-handoff-line';
        if (_rickieNeutral()) {
            // An Off account has no insight on a day whose insight is one of
            // Rickie's own asides, so the line names what actually follows.
            rickieHandoff.textContent = daily.insight ? 'Ready for today’s insight?'
                : (daily.brain_boost ? 'Ready for today’s Brain Boost?' : '');
        } else {
            var handoffPoolKey = (!isGuest && bannerStreak === 7) ? 'firstWeek' : 'general';
            rickieHandoff.textContent = '🦝 ' + _pickRickieLine(handoffPoolKey) + ' Ready for today’s insight?';
        }
        if (rickieHandoff.textContent) list.appendChild(rickieHandoff);

        if (daily.insight) {
            list.appendChild(renderInsightCard(daily.insight));
        }
        if (daily.brain_boost) {
            list.appendChild(renderBrainBoostCard(daily.brain_boost));
        }
    }

    // Render exercises. The first undone one is marked so the eye has somewhere
    // to land; every one of them stays tappable in any order.
    var _nextUndoneKey = (daily.exercises.find(function (e) { return !e.completed; }) || {}).key;
    daily.exercises.forEach(function (ex) {
        list.appendChild(renderDailyExercise(ex, ex.key === _nextUndoneKey));
    });

    // Before completion, tease what's coming so a first-timer knows Insight and
    // Brain Boost exist — a quiet heads-up, not an unlock. (After 5/5 they're
    // rendered in full above.)
    if (daily.completed_count < 5 && (daily.insight || daily.brain_boost)) {
        list.appendChild(renderNextUpTeaser(daily));
    }

    // Progress text
    var progressText = document.getElementById('daily-progress-text');
    if (progressText) {
        if (daily.completed_count === 5) {
            progressText.textContent = '5 / 5 complete 🔥';
        } else {
            progressText.textContent = daily.completed_count + ' / 5 completed';
        }
    }
}

// ── Streak milestone copy ─────────────────────────────────────────────────────

var STREAK_MILESTONES = {
    1:   'Day 1. The streak starts here.',
    2:   'Day 2. You came back.',
    3:   '3 days in a row. You\'re building something.',
    4:   'The beginning of something real.',
    5:   'Almost there.',
    6:   'One more day.',
    7:   'One week straight. This is becoming real.',
    14:  '14 days. You haven\'t broken it.',
    30:  '30 days. A month of showing up.',
    100: '100 days. That changes a person.'
};

function getStreakBannerCopy(streak) {
    if (STREAK_MILESTONES[streak]) return STREAK_MILESTONES[streak];
    if (streak > 1) return streak + '-day streak. Keep it going.';
    return 'Mission complete.';
}

// ── Guest completion banner ───────────────────────────────────────────────────

function renderGuestCompleteBanner() {
    var banner = document.createElement('div');
    banner.className = 'daily-complete-banner guest-complete-banner';

    var topRow = document.createElement('div');
    topRow.className = 'guest-banner-top';

    var emoji = document.createElement('span');
    emoji.className = 'complete-emoji';
    emoji.textContent = '🔥';

    var textDiv = document.createElement('div');

    var title = document.createElement('p');
    title.className = 'complete-title';
    // Guest mode keeps nothing, and signing up carries nothing across, so
    // this banner must not promise a streak (R1 D5). Same truth as the top
    // guest banner: "Nothing here is saved."
    title.textContent = 'All five done';

    var sub = document.createElement('p');
    sub.className = 'complete-sub';
    sub.textContent = 'That was a look around.';

    textDiv.appendChild(title);
    textDiv.appendChild(sub);
    topRow.appendChild(emoji);
    topRow.appendChild(textDiv);

    var desc = document.createElement('p');
    desc.className = 'guest-banner-desc';
    desc.textContent = 'Nothing from guest mode is saved. Create a free account and your streak starts with your first mission there.';

    var actions = document.createElement('div');
    actions.className = 'guest-banner-actions';

    var createBtn = document.createElement('button');
    createBtn.className = 'btn-primary';
    createBtn.textContent = 'Create Account';
    createBtn.addEventListener('click', function () {
        fireEvent('guest_create_account_click');
        handleExitGuest();
        showTab('register');
    });

    var loginBtn = document.createElement('button');
    loginBtn.className = 'btn-guest-login';
    loginBtn.textContent = 'Log In';
    loginBtn.addEventListener('click', function () {
        handleExitGuest();
    });

    actions.appendChild(createBtn);
    actions.appendChild(loginBtn);

    banner.appendChild(topRow);
    banner.appendChild(desc);
    banner.appendChild(actions);

    return banner;
}

// ── Today's Insight card ──────────────────────────────────────────────────────

// A quiet pre-completion teaser (not the content) so Insight + Brain Boost are
// discoverable before the mission is finished.
function renderNextUpTeaser(daily) {
    var teaser = document.createElement('div');
    teaser.className = 'next-up-teaser';
    var bits = [];
    if (daily.insight) bits.push('today’s Insight ✨');
    if (daily.brain_boost) bits.push('a Brain Boost 🧠');
    var p = document.createElement('p');
    p.textContent = 'After your 5 — ' + bits.join(' and ') + '.';
    teaser.appendChild(p);
    return teaser;
}

function renderInsightCard(insight) {
    var card = document.createElement('div');
    card.className = 'insight-card';

    var teaser = document.createElement('div');
    teaser.className = 'insight-teaser';

    var teaserTop = document.createElement('div');
    teaserTop.className = 'insight-teaser-top';

    var teaserAvatar = document.createElement('img');
    teaserAvatar.className = 'rickie-avatar-sm';
    teaserAvatar.src = RICKIE_EXPRESSION_SVG.neutral;
    teaserAvatar.alt = 'Rickie';

    // The slot rotates across kinds of discovery now, so the teaser says which
    // one is behind it. "Rickie found today's Insight" in front of a riddle
    // reads as a mislabel, and the tease is the whole point of the card.
    var KINDS = {
        fact:       { tease: "Rickie found something out.",      label: 'Did you know' },
        movement:   { tease: "Rickie found something out.",      label: 'Did you know' },
        riddle:     { tease: "Rickie has a riddle for you.",     label: 'Riddle' },
        experiment: { tease: "Rickie wants you to try something.", label: 'Try this' },
        rickie:     { tease: "Rickie has an opinion.",           label: 'Rickie says' }
    };
    // Off: the same card in plain words. (A 'rickie' insight, his own
    // first-person aside, is not sent to an Off account at all; see /api/daily.)
    var PLAIN_TEASE = {
        fact:       "Today's insight is ready.",
        movement:   "Today's insight is ready.",
        riddle:     "Today's riddle is ready.",
        experiment: "Something to try today.",
        rickie:     "Today's insight is ready."
    };
    var kind = KINDS[insight.type] || KINDS.fact;
    var off = _rickieOff();

    var teaserText = document.createElement('p');
    teaserText.className = 'insight-teaser-text';
    teaserText.textContent = off ? (PLAIN_TEASE[insight.type] || PLAIN_TEASE.fact)
                                 : '🦝 ' + kind.tease;

    teaserTop.appendChild(teaserAvatar);
    teaserTop.appendChild(teaserText);

    var revealBtn = document.createElement('button');
    revealBtn.className = 'insight-reveal-btn';
    revealBtn.textContent = insight.type === 'riddle' ? 'Hear the riddle' : 'Reveal';

    teaser.appendChild(teaserTop);
    teaser.appendChild(revealBtn);

    var revealed = document.createElement('div');
    revealed.className = 'insight-revealed';
    revealed.hidden = true;

    var category = document.createElement('p');
    category.className = 'insight-category';
    category.textContent = (off && insight.type === 'rickie') ? 'A thought' : kind.label;

    revealed.appendChild(category);

    if (insight.type === 'riddle') {
        // The answer is stored after a blank line. Showing both at once is
        // just telling somebody a fact in the shape of a question.
        var parts = insight.text.split('\n\n');
        var riddleQ = document.createElement('p');
        riddleQ.className = 'insight-text';
        riddleQ.textContent = parts[0];
        revealed.appendChild(riddleQ);

        var answer = document.createElement('p');
        answer.className = 'insight-text insight-riddle-answer';
        answer.textContent = parts.slice(1).join('\n\n');
        answer.hidden = true;

        var showAnswer = document.createElement('button');
        showAnswer.className = 'insight-tell-more';
        showAnswer.textContent = 'Give up? →';
        showAnswer.addEventListener('click', function () {
            answer.hidden = false;
            showAnswer.remove();
        });
        revealed.appendChild(answer);
        revealed.appendChild(showAnswer);
    } else {
        var text = document.createElement('p');
        text.className = 'insight-text';
        text.textContent = insight.text;
        revealed.appendChild(text);
    }

    // "Tell me more" opens Ask Rickie, which Off does not have.
    if (!isGuest && !off && _askRickieAllowed() && (insight.type === 'fact' || insight.type === 'movement'
                             || insight.type === 'experiment')) {
        var tellMore = document.createElement('button');
        tellMore.className = 'insight-tell-more';
        tellMore.textContent = 'Tell me more →';
        tellMore.addEventListener('click', function () {
            openCoach({ type: 'insight', insight_text: insight.text, insight_category: insight.category });
        });
        revealed.appendChild(tellMore);
    }

    revealBtn.addEventListener('click', function () {
        teaser.hidden = true;
        revealed.hidden = false;
    });

    card.appendChild(teaser);
    card.appendChild(revealed);

    return card;
}

// ── Brain Boost card (own card, multiple choice, answer once, no penalties) ───

function renderBrainBoostCard(brainBoost) {
    var card = document.createElement('div');
    card.className = 'insight-card';

    var teaser = document.createElement('div');
    teaser.className = 'insight-teaser';

    var teaserTop = document.createElement('div');
    teaserTop.className = 'insight-teaser-top';

    var teaserAvatar = document.createElement('img');
    teaserAvatar.className = 'rickie-avatar-sm';
    teaserAvatar.src = RICKIE_EXPRESSION_SVG.neutral;
    teaserAvatar.alt = 'Rickie';

    var teaserText = document.createElement('p');
    teaserText.className = 'insight-teaser-text';
    teaserText.textContent = _rickieOff() ? 'Today\'s Brain Boost is ready.'
                                          : '🦝 Rickie found today\'s Brain Boost...';

    teaserTop.appendChild(teaserAvatar);
    teaserTop.appendChild(teaserText);

    var revealBtn = document.createElement('button');
    revealBtn.className = 'insight-reveal-btn';
    revealBtn.textContent = 'Reveal Brain Boost';

    teaser.appendChild(teaserTop);
    teaser.appendChild(revealBtn);

    var revealed = document.createElement('div');
    revealed.className = 'insight-revealed';
    revealed.hidden = true;
    revealed.appendChild(renderBrainBoostQuestion(brainBoost));

    revealBtn.addEventListener('click', function () {
        teaser.hidden = true;
        revealed.hidden = false;
    });

    card.appendChild(teaser);
    card.appendChild(revealed);

    return card;
}

function renderBrainBoostQuestion(brainBoost) {
    var wrap = document.createElement('div');
    wrap.className = 'bb-question-wrap';

    var qText = document.createElement('p');
    qText.className = 'bb-question-text';
    qText.textContent = brainBoost.question;
    wrap.appendChild(qText);

    var optionsWrap = document.createElement('div');
    optionsWrap.className = 'bb-options';

    var feedback = document.createElement('p');
    feedback.className = 'bb-feedback';
    feedback.hidden = true;

    var explanation = document.createElement('p');
    explanation.className = 'bb-explanation';
    explanation.hidden = true;

    var pointsNote = document.createElement('p');
    pointsNote.className = 'bb-points-note';
    pointsNote.hidden = true;

    function showResult(correct, points, correctIndex, explanationText, selectedIndex) {
        var buttons = optionsWrap.querySelectorAll('.bb-option-btn');
        buttons.forEach(function (btn, i) {
            btn.disabled = true;
            if (i === correctIndex) btn.classList.add('bb-option-correct');
            else if (i === selectedIndex) btn.classList.add('bb-option-incorrect');
        });
        feedback.textContent = _rickieOff()
            ? (correct ? 'You got it!' : 'Not quite — but you still learned something.')
            : correct
            ? '🦝 Rickie\'s impressed — you got it!'
            : '🦝 Not quite — but you still learned something.';
        feedback.className = 'bb-feedback ' + (correct ? 'bb-feedback-correct' : 'bb-feedback-incorrect');
        feedback.hidden = false;

        if (explanationText) {
            explanation.textContent = explanationText;
            explanation.hidden = false;
        }

        // "XP", not "points". The same award was announced as "+3 points"
        // inline and "+3 XP" in the toast a second later, which reads as two
        // different currencies to anybody not reading the source. The app has
        // two real currencies already (XP and acorns); it does not need a
        // third name for one of them.
        pointsNote.textContent = '+' + points + ' XP';
        pointsNote.hidden = false;
    }

    brainBoost.options.forEach(function (opt, i) {
        var btn = document.createElement('button');
        btn.className = 'bb-option-btn';
        btn.textContent = opt;
        optionsWrap.appendChild(btn);

        if (brainBoost.answered) {
            btn.disabled = true;
        } else {
            btn.addEventListener('click', async function () {
                var buttons = optionsWrap.querySelectorAll('.bb-option-btn');
                buttons.forEach(function (b) { b.disabled = true; });

                var result = await api('/api/brain-boost/answer', 'POST',
                                       { selected_index: i, mission_date: currentMissionDate });
                if (result && result.status === 409 && result.data &&
                        result.data.error === 'day_changed') {
                    await _showCurrentMission(result.data);
                    return;
                }
                if (!result || result.status !== 200) {
                    buttons.forEach(function (b) { b.disabled = false; });
                    feedback.textContent = "Couldn't save that — try again later.";
                    feedback.className = 'bb-feedback';
                    feedback.hidden = false;
                    return;
                }
                showResult(result.data.correct, result.data.points_earned, result.data.correct_index, result.data.explanation, i);

                var summary = _summarizeProgress(result.data);
                // Brain Boost reactions are Full-only — quiet mode explicitly
                // treats Brain Boost as noise to suppress, not just per-exercise.
                if ((summary.xp > 0 || summary.acorns > 0) && _rickieMode() === 'full') {
                    var poolKey = result.data.correct ? 'brainBoostCorrect' : 'brainBoostIncorrect';
                    showRickieReaction(_pickRickieLine(poolKey), summary);
                    if (window.RickieRoam) {
                        window.RickieRoam.react(result.data.correct
                            ? 'answered_right' : 'answered_wrong');
                    }
                    // Only "correct" has a defined expression mapping — incorrect
                    // answers leave the current expression as-is rather than
                    // inventing an unspecified one.
                    if (result.data.correct) {
                        currentRickieExpression = getRickieExpression({ type: 'brain_boost_correct' });
                        _applyRickieExpression();
                    }
                }

                // A milestone crossed here (100 Brain Boosts, or a level/XP
                // threshold the answer pushed past) is announced even in quiet
                // mode -- it is milestone-significant, unlike the answer itself.
                _announceMilestones(result.data.milestones_unlocked);
            _announceFilters(result.data.filters_unlocked);

                // Brain Boost now awards XP/acorns too, so refresh from /api/me
                // rather than hand-patching a single counter.
                var meResult = await api('/api/me');
                if (meResult && meResult.status === 200) {
                    currentUser = meResult.data;
                    renderJourneyCard();
                }
            });
        }
    });

    if (brainBoost.answered) {
        showResult(brainBoost.correct, brainBoost.points_earned, brainBoost.correct_index, brainBoost.explanation);
    }

    wrap.appendChild(optionsWrap);
    wrap.appendChild(feedback);
    wrap.appendChild(explanation);
    wrap.appendChild(pointsNote);
    return wrap;
}

var CATEGORY_PILL = {
    upper_body:   'pill-upper-body',
    lower_body:   'pill-lower-body',
    core:         'pill-core',
    mobility:     'pill-mobility',
    conditioning: 'pill-conditioning',
};

// ── Coach modal data ───────────────────────────────────────────────────────────
// Static content for every exercise in the library.
// mistakes: common form errors to correct. tip: one actionable beginner cue.

var COACH_DATA = {
    "wall_push_up": {
        "what": "Push against a wall like you're trying to push it away.",
        "how": [
            "Stand facing a wall, an arm's length away.",
            "Put your hands on the wall at shoulder height.",
            "Bend your elbows and lean your chest toward the wall.",
            "Push back until your arms are straight again."
        ],
        "why": "Makes your arms and chest stronger without needing to get on the floor.",
        "mistakes": [
            "Standing too close to the wall, which makes it too easy.",
            "Letting your back curve instead of staying straight.",
            "Moving too fast instead of slow and controlled."
        ],
        "tip": "Stand a little farther from the wall as it gets easier."
    },
    "knee_push_up": {
        "what": "A push-up you do with your knees on the floor to make it easier.",
        "how": [
            "Get on your hands and knees on the floor.",
            "Keep your back flat, like a tabletop.",
            "Bend your elbows and lower your chest toward the floor.",
            "Push back up until your arms are straight."
        ],
        "why": "Builds arm and chest strength while your knees help take some of the weight.",
        "mistakes": [
            "Letting your hips droop down or stick up in the air.",
            "Only bending halfway instead of going all the way down.",
            "Holding your breath instead of breathing normally."
        ],
        "tip": "Put a towel or pillow under your knees if the floor feels hard."
    },
    "arm_circles": {
        "what": "Make big circles in the air with your arms, like you're swimming.",
        "how": [
            "Stand with your arms stretched out to the sides.",
            "Make small circles forward in the air.",
            "After a while, switch and circle backward.",
            "Keep your arms at shoulder height the whole time."
        ],
        "why": "Warms up your shoulders and helps them move more easily.",
        "mistakes": [
            "Letting your shoulders creep up toward your ears.",
            "Making the circles so big and fast that you lose control.",
            "Dropping your arms below shoulder height."
        ],
        "tip": "Point your thumbs up to the ceiling — it makes the circles easier to control."
    },
    "shoulder_tap": {
        "what": "Hold yourself up like a tabletop and tap your shoulder with one hand.",
        "how": [
            "Get into a push-up position with arms straight.",
            "Keep your hips still and your body steady.",
            "Lift one hand and tap the opposite shoulder.",
            "Put it back down and switch hands."
        ],
        "why": "Helps you stay steady and strong through your whole body.",
        "mistakes": [
            "Letting your hips wiggle side to side with each tap.",
            "Looking up instead of down at the floor.",
            "Putting your feet too wide apart to make it easier."
        ],
        "tip": "Try placing a small object on your lower back — if it falls off, slow down and steady yourself."
    },
    "chest_opener": {
        "what": "Stretch your arms behind you like you're about to give a big hug from behind.",
        "how": [
            "Stand up tall.",
            "Clasp your hands together behind your back.",
            "Gently squeeze your shoulder blades together and lift your chest.",
            "Hold still and breathe for 30 seconds."
        ],
        "why": "Helps loosen up shoulders that get tight from sitting or looking at screens.",
        "mistakes": [
            "Arching your lower back to lift your arms higher.",
            "Holding tension in your neck instead of relaxing.",
            "Letting go after just a couple seconds instead of holding it."
        ],
        "tip": "Pull your shoulders back and down, not up — think 'proud chest,' not 'shrug.'"
    },
    "floor_tricep_dip": {
        "what": "Lower your body up and down using just your arms while sitting on the floor.",
        "how": [
            "Sit on the floor with your knees bent and feet flat.",
            "Put your hands on the floor beside your hips, fingers pointing forward.",
            "Lift your hips up and bend your elbows to lower yourself down.",
            "Push back up until your arms are straight."
        ],
        "why": "Builds strength in the back of your arms.",
        "mistakes": [
            "Letting your shoulders roll forward instead of staying open.",
            "Letting your elbows point out to the sides instead of straight back.",
            "Putting your hands too far away from your hips, which strains your wrists."
        ],
        "tip": "Keep your feet close to your body to make this easier when you're starting out."
    },
    "bodyweight_squat": {
        "what": "Pretend you're sitting down into an invisible chair, then stand back up.",
        "how": [
            "Stand with your feet about shoulder-width apart.",
            "Push your hips back and bend your knees like you're sitting down.",
            "Go down until your thighs are about flat, like a chair seat.",
            "Push through your feet to stand back up."
        ],
        "why": "Makes your legs strong for everyday things like standing up and climbing stairs.",
        "mistakes": [
            "Letting your knees cave in toward each other.",
            "Rising up onto your toes instead of staying flat-footed.",
            "Leaning so far forward that you tip onto your toes."
        ],
        "tip": "Squat down toward a chair without sitting all the way — it helps you find the right depth."
    },
    "reverse_lunge": {
        "what": "Step one foot backward and dip down like you're bowing.",
        "how": [
            "Stand tall with your feet together.",
            "Step one foot backward.",
            "Bend both knees until the back knee almost touches the floor.",
            "Push off your front foot to stand back up and return your feet together."
        ],
        "why": "Builds leg strength and helps you balance better.",
        "mistakes": [
            "Leaning your whole body too far forward.",
            "Letting your front knee go too far past your toes.",
            "Pushing off your back foot instead of your front foot to stand up."
        ],
        "tip": "Pick a spot on the wall to stare at — it helps you stay tall and balanced."
    },
    "glute_bridge": {
        "what": "Lie on your back and lift your hips up like a bridge.",
        "how": [
            "Lie on your back with your knees bent and feet flat on the floor.",
            "Press your feet down and lift your hips toward the ceiling.",
            "Make a straight line from your shoulders to your knees.",
            "Lower back down slowly and repeat."
        ],
        "why": "Strengthens your bottom and lower back muscles, which helps your posture.",
        "mistakes": [
            "Placing your feet too far away from your body.",
            "Only lifting your hips partway up.",
            "Letting your knees fall apart at the top."
        ],
        "tip": "Squeeze your bottom muscles tight for one second at the very top of each lift."
    },
    "calf_raise": {
        "what": "Rise up onto your toes like you're trying to reach something on a high shelf.",
        "how": [
            "Stand with your feet about hip-width apart.",
            "Rise up onto your tiptoes as high as you can.",
            "Pause for a second at the top.",
            "Slowly lower back down."
        ],
        "why": "Strengthens the muscles in the back of your lower legs.",
        "mistakes": [
            "Bouncing quickly instead of pausing at the bottom.",
            "Letting your ankles roll outward.",
            "Using a quick jerky motion instead of slow control."
        ],
        "tip": "Try this standing on the edge of a step for an extra stretch once it feels easy."
    },
    "wall_sit": {
        "what": "Slide down a wall and hold still like you're sitting in an invisible chair.",
        "how": [
            "Stand with your back against a wall.",
            "Slide down until your thighs are flat, like sitting in a chair.",
            "Keep your knees right above your ankles.",
            "Hold still for the time given, then slide back up."
        ],
        "why": "Builds leg strength and teaches your muscles to hold steady.",
        "mistakes": [
            "Not sliding down far enough — aim for a flat seat, not a half-squat.",
            "Pushing down on your knees with your hands.",
            "Letting your feet slide too close to the wall."
        ],
        "tip": "Keep your arms relaxed at your sides or crossed over your chest — no hands on your legs."
    },
    "step_up": {
        "what": "Step up onto a stair like you're climbing, one foot at a time.",
        "how": [
            "Stand facing a sturdy step or stair.",
            "Step up with one foot, placing it fully on the step.",
            "Bring your other foot up to meet it.",
            "Step back down and repeat, then switch which foot leads."
        ],
        "why": "Builds leg strength using a movement you already do every day.",
        "mistakes": [
            "Pushing off your back foot instead of the leg on the step.",
            "Using a step so high it's hard to keep your balance.",
            "Leaning your body far forward instead of staying upright."
        ],
        "tip": "Pause for a second at the top with your leg straight before stepping back down."
    },
    "dead_bug": {
        "what": "Lie on your back and move your arms and legs like a bug stuck on its back.",
        "how": [
            "Lie on your back with your arms pointing at the ceiling and knees bent.",
            "Slowly lower one arm and the opposite leg toward the floor.",
            "Stop just before they touch.",
            "Bring them back up and switch sides."
        ],
        "why": "Helps your middle and your arms and legs learn to work together.",
        "mistakes": [
            "Letting your lower back lift off the floor.",
            "Moving too fast instead of slow and smooth.",
            "Holding your breath instead of breathing normally."
        ],
        "tip": "Press your lower back into the floor and try to keep it there the whole time."
    },
    "bird_dog": {
        "what": "Pretend you're a dog pointing at something.",
        "how": [
            "Get on your hands and knees.",
            "Reach your right arm forward.",
            "Stretch your left leg behind you.",
            "Hold for a second.",
            "Switch sides."
        ],
        "why": "Improves balance and helps strengthen your middle.",
        "mistakes": [
            "Letting one hip twist up higher than the other.",
            "Reaching so high that your back arches.",
            "Rushing instead of holding still for a moment at the top."
        ],
        "tip": "Imagine balancing a cup of water on your back — try not to spill it."
    },
    "knee_plank": {
        "what": "Hold your body still like a stiff board, resting on your knees.",
        "how": [
            "Get on the floor on your forearms and knees.",
            "Make a straight line from your head to your knees.",
            "Keep your tummy muscles tight and breathe steadily.",
            "Hold still for the time given."
        ],
        "why": "Builds strength in your middle, which helps with balance and posture.",
        "mistakes": [
            "Letting your hips poke up high in the air.",
            "Looking up instead of down at the floor.",
            "Letting your back sag toward the floor."
        ],
        "tip": "Picture a broomstick balanced along your back — keep it from rolling off."
    },
    "crunch": {
        "what": "Curl your shoulders up off the floor like a turtle peeking out of its shell.",
        "how": [
            "Lie on your back with your knees bent and feet flat.",
            "Put your hands lightly behind your head or crossed on your chest.",
            "Curl your shoulders up off the floor.",
            "Lower back down slowly and repeat."
        ],
        "why": "Strengthens your belly muscles.",
        "mistakes": [
            "Pulling on your neck with your hands.",
            "Using a fast jerky motion instead of a slow curl.",
            "Lifting your whole back off the floor instead of just your shoulders."
        ],
        "tip": "Picture lifting your shoulder blades just an inch off the floor — you don't need to sit all the way up."
    },
    "bent_knee_leg_raise": {
        "what": "Lie on your back and lower your bent legs toward the floor without touching.",
        "how": [
            "Lie on your back with your knees bent and lifted toward your chest.",
            "Slowly lower your feet toward the floor.",
            "Stop just before your feet touch.",
            "Lift your knees back up and repeat."
        ],
        "why": "Strengthens your lower belly muscles.",
        "mistakes": [
            "Letting your lower back lift off the floor as your legs lower.",
            "Letting your feet touch the floor between reps.",
            "Moving too quickly instead of slow and controlled."
        ],
        "tip": "Keep your lower back pressed flat against the floor the entire time."
    },
    "superman": {
        "what": "Pretend you're Superman flying through the air.",
        "how": [
            "Lie on your stomach.",
            "Lift your arms slightly.",
            "Lift your legs slightly.",
            "Hold for the required time.",
            "Lower and relax."
        ],
        "why": "Helps strengthen your back.",
        "mistakes": [
            "Lifting so high that your neck cranks back uncomfortably.",
            "Holding your breath instead of breathing normally.",
            "Jerking up quickly instead of lifting smoothly."
        ],
        "tip": "Look down at the floor the whole time to keep your neck comfortable."
    },
    "cat_cow": {
        "what": "Move like a cat stretching, then like a cow with its belly sagging.",
        "how": [
            "Get on your hands and knees.",
            "Breathe in and let your belly dip down while you lift your head (the cow).",
            "Breathe out and round your back up toward the ceiling, tucking your chin (the cat).",
            "Keep moving slowly back and forth with your breathing."
        ],
        "why": "Loosens up your back and feels relaxing.",
        "mistakes": [
            "Moving too fast instead of slow and gentle.",
            "Forgetting to breathe along with the movement.",
            "Only moving your head instead of your whole back."
        ],
        "tip": "Imagine a string pulling your belly button up and down with each breath."
    },
    "hip_flexor_kneeling": {
        "what": "Kneel down with one leg forward, like you're about to propose, and lean forward gently.",
        "how": [
            "Kneel on one knee with the other foot flat on the floor in front of you.",
            "Keep your body tall and upright.",
            "Gently shift your weight forward until you feel a stretch in the front of your back hip.",
            "Hold still and breathe, then switch legs."
        ],
        "why": "Loosens up tight hips, which often get stiff from sitting a lot.",
        "mistakes": [
            "Leaning your whole upper body forward instead of just shifting your hips.",
            "Bouncing instead of holding the stretch still.",
            "Forgetting to switch and stretch the other side."
        ],
        "tip": "If your knee on the floor is sore, put a folded towel or pillow under it."
    },
    "standing_hamstring_stretch": {
        "what": "Stretch the back of your leg like you're trying to touch your toes with one foot up high.",
        "how": [
            "Place one foot on a low step or stool.",
            "Keep that leg mostly straight.",
            "Lean forward from your hips with a flat back until you feel a stretch behind your thigh.",
            "Hold still, then switch legs."
        ],
        "why": "Loosens up the back of your legs, which helps you move more freely.",
        "mistakes": [
            "Rounding your back forward instead of keeping it flat.",
            "Bouncing instead of holding the stretch still.",
            "Choosing a surface so high it hurts instead of stretches."
        ],
        "tip": "Only lean forward until you feel a gentle pull — it should never hurt."
    },
    "childs_pose": {
        "what": "Sit back on your heels and stretch forward like you're bowing.",
        "how": [
            "Kneel down and sit back onto your heels.",
            "Stretch your arms forward on the floor.",
            "Rest your forehead down.",
            "Breathe slowly and let your body relax."
        ],
        "why": "Helps you relax and gently stretches your back.",
        "mistakes": [
            "Holding tension in your shoulders instead of letting them relax.",
            "Breathing fast and shallow instead of slow and deep.",
            "Forcing your hips down instead of letting them sink naturally."
        ],
        "tip": "Let your whole body feel heavy, like you're melting into the floor."
    },
    "thoracic_rotation": {
        "what": "Sit cross-legged and twist your upper body like you're looking behind you.",
        "how": [
            "Sit cross-legged with one hand resting behind your head.",
            "Keep your hips facing forward.",
            "Twist your upper body to bring that elbow backward.",
            "Return to the front and switch sides."
        ],
        "why": "Helps your upper back twist and move more easily.",
        "mistakes": [
            "Twisting from your hips instead of your upper back.",
            "Forcing the twist too far instead of going gently.",
            "Forgetting to do both sides evenly."
        ],
        "tip": "Move slowly and only twist as far as feels comfortable."
    },
    "ankle_circles": {
        "what": "Draw circles in the air with your foot, like stirring a pot with your toes.",
        "how": [
            "Lift one foot slightly off the floor.",
            "Slowly draw circles with your foot, like stirring a big pot.",
            "Do all your circles one way, then switch direction.",
            "Put that foot down and switch to the other foot."
        ],
        "why": "Keeps your ankles loose and moving well.",
        "mistakes": [
            "Moving too fast instead of slow and controlled.",
            "Making circles too small to really feel the stretch.",
            "Forgetting to do both directions and both feet."
        ],
        "tip": "Pretend your big toe is a pencil drawing the biggest circle it can."
    },
    "marching_in_place": {
        "what": "March like you're in a parade, lifting your knees high.",
        "how": [
            "Stand up tall.",
            "Lift one knee up to about hip height.",
            "Lower it and lift the other knee.",
            "Swing your arms naturally as you march."
        ],
        "why": "Gets your heart pumping without any jumping or hard moves.",
        "mistakes": [
            "Slouching forward instead of standing tall.",
            "Barely lifting your knees instead of bringing them up high.",
            "Forgetting to swing your arms, which helps you keep rhythm."
        ],
        "tip": "Pretend you're marching to your favorite song to keep a steady beat."
    },
    "jumping_jack": {
        "what": "Jump while spreading your arms and legs out like a starfish, then jump back together.",
        "how": [
            "Stand with your feet together and arms at your sides.",
            "Jump your feet out wide while raising your arms overhead.",
            "Jump your feet back together while lowering your arms.",
            "Keep repeating at a steady pace."
        ],
        "why": "Gets your whole body moving and your heart beating faster.",
        "mistakes": [
            "Landing hard and stiff instead of soft and bent.",
            "Letting your arms and legs move out of sync.",
            "Going so fast that your form falls apart."
        ],
        "tip": "Land softly on the balls of your feet, like a cat."
    },
    "step_touch": {
        "what": "Step side to side like a simple dance move.",
        "how": [
            "Step one foot out to the side.",
            "Bring your other foot in to meet it.",
            "Step back the other direction.",
            "Keep going side to side at a steady pace."
        ],
        "why": "Gets your heart rate up gently, with no jumping needed.",
        "mistakes": [
            "Taking steps so small that it barely counts as exercise.",
            "Looking down at your feet instead of ahead.",
            "Forgetting to swing your arms along with your steps."
        ],
        "tip": "Try clapping your hands together each time your feet meet — it adds rhythm."
    },
    "standing_bicycle": {
        "what": "Stand and twist while lifting your knees, like pedaling a bike standing up.",
        "how": [
            "Stand with your hands gently behind your head.",
            "Lift one knee up while twisting the opposite elbow toward it.",
            "Lower and switch to the other side.",
            "Keep alternating in a smooth rhythm."
        ],
        "why": "Works your middle and gets your heart pumping at the same time.",
        "mistakes": [
            "Pulling hard on your neck with your hands.",
            "Rushing so fast that the twisting motion disappears.",
            "Leaning too far backward instead of staying upright."
        ],
        "tip": "Move slowly at first to get the twist-and-lift feeling right, then speed up."
    },
    "low_skip": {
        "what": "Skip in place gently, like skipping rope without the rope.",
        "how": [
            "Stand with your feet hip-width apart.",
            "Hop lightly from one foot to the other.",
            "Keep the hops small and close to the floor.",
            "Swing your arms naturally as you go."
        ],
        "why": "Gets your heart pumping with gentle, joint-friendly hops.",
        "mistakes": [
            "Jumping too high instead of keeping hops low and light.",
            "Landing flat-footed and heavy instead of soft.",
            "Forgetting to breathe steadily as you go."
        ],
        "tip": "Imagine you're skipping over a low rope just inches off the ground."
    },
    "boxer_shuffle": {
        "what": "Bounce lightly from foot to foot like a boxer warming up.",
        "how": [
            "Stand with your knees slightly bent.",
            "Bounce gently from one foot to the other.",
            "Keep the movement small and quick.",
            "Let your arms move naturally at your sides."
        ],
        "why": "Warms up your whole body and gets your heart beating faster.",
        "mistakes": [
            "Bouncing too high instead of keeping it light and quick.",
            "Locking your knees straight instead of staying slightly bent.",
            "Tensing your shoulders up instead of staying loose."
        ],
        "tip": "Stay light on your feet, like you're standing on hot sand."
    },
    "push_up": {
        "what": "Lower your whole body down and push it back up using just your arms.",
        "how": [
            "Get into a high push-up position with your hands under your shoulders.",
            "Keep your body in a straight line from head to feet.",
            "Bend your elbows to lower your chest almost to the floor.",
            "Push back up until your arms are fully straight."
        ],
        "why": "Builds strength in your arms, chest, and middle all at once.",
        "mistakes": [
            "Letting your hips sag down or poke up.",
            "Only lowering halfway instead of all the way down.",
            "Flaring your elbows straight out to the sides."
        ],
        "tip": "If this is too hard right now, try the knee version first and work up to this."
    },
    "diamond_push_up": {
        "what": "Do a push-up with your hands close together making a diamond shape.",
        "how": [
            "Get into a push-up position with your hands close together under your chest.",
            "Touch your thumbs and index fingers together to form a diamond shape.",
            "Lower your chest down while keeping your elbows close to your sides.",
            "Push back up until your arms are straight."
        ],
        "why": "Builds extra strength in the back of your arms.",
        "mistakes": [
            "Letting your elbows flare out wide instead of staying close.",
            "Letting your hips sag instead of staying in a straight line.",
            "Placing your hands too far forward instead of under your chest."
        ],
        "tip": "Start with the knee version of this if the regular push-up is still tricky."
    },
    "pike_push_up": {
        "what": "Make an upside-down V shape with your body and lower your head toward the floor.",
        "how": [
            "Start with your hips lifted high and hands and feet on the floor, making an upside-down V.",
            "Bend your elbows to lower the top of your head toward the floor.",
            "Pause briefly near the bottom.",
            "Push back up until your arms are straight."
        ],
        "why": "Builds strength in your shoulders.",
        "mistakes": [
            "Letting your hips drop instead of staying lifted high.",
            "Lowering your head too fast instead of with control.",
            "Placing your hands too close to your feet, which can feel cramped."
        ],
        "tip": "Walk your feet a bit closer to your hands to make the V shape steeper and the move easier."
    },
    "decline_push_up": {
        "what": "Do a push-up with your feet up on something higher than your hands.",
        "how": [
            "Place your feet on a sturdy elevated surface like a step or low chair.",
            "Put your hands on the floor, slightly wider than your shoulders.",
            "Lower your chest toward the floor, keeping your body in a straight line.",
            "Push back up until your arms are straight."
        ],
        "why": "Makes a regular push-up harder by shifting more weight to your arms.",
        "mistakes": [
            "Letting your hips sag or rise instead of staying in line.",
            "Choosing a surface so high or unstable that you feel wobbly.",
            "Rushing through reps instead of moving with control."
        ],
        "tip": "Start with a lower surface and work your way up to something taller."
    },
    "wide_push_up": {
        "what": "Do a push-up with your hands spread out wider than usual.",
        "how": [
            "Get into a push-up position with your hands wider than your shoulders.",
            "Keep your body in a straight line from head to feet.",
            "Bend your elbows out to the sides as you lower your chest.",
            "Push back up until your arms are straight."
        ],
        "why": "Works your chest muscles a little differently than a regular push-up.",
        "mistakes": [
            "Spreading your hands so wide it strains your shoulders.",
            "Letting your hips sag toward the floor.",
            "Only lowering partway instead of going all the way down."
        ],
        "tip": "If your shoulders feel uncomfortable, bring your hands in a little closer."
    },
    "sphinx_push_up": {
        "what": "Push up from your forearms to your hands one arm at a time, then lower back down.",
        "how": [
            "Start lying on your forearms like a sphinx statue.",
            "Press into one palm and straighten that arm.",
            "Press into the other palm and straighten that arm too, so you're in a high push-up position.",
            "Lower back down to your forearms one arm at a time, keeping your hips steady."
        ],
        "why": "Builds strength and control through your arms and shoulders.",
        "mistakes": [
            "Letting your hips twist or dip as you push up.",
            "Rushing through instead of moving one arm at a time with control.",
            "Letting your hips sag toward the floor."
        ],
        "tip": "Move slowly and imagine a flat tray balanced on your back that you can't spill."
    },
    "jump_squat": {
        "what": "Squat down low, then jump up high into the air.",
        "how": [
            "Stand with your feet shoulder-width apart.",
            "Bend your knees and lower into a squat.",
            "Push off the floor and jump straight up.",
            "Land softly with bent knees and go straight into the next squat."
        ],
        "why": "Builds powerful legs and gets your heart pumping fast.",
        "mistakes": [
            "Landing stiff-legged instead of bending your knees to land softly.",
            "Not squatting low enough before jumping.",
            "Landing off-balance instead of in a controlled squat."
        ],
        "tip": "Focus on landing as quietly and softly as possible — that means you're doing it right."
    },
    "walking_lunge": {
        "what": "Step forward into a lunge, then bring your back foot through to take the next step.",
        "how": [
            "Step forward with one foot into a lunge.",
            "Lower your back knee toward the floor.",
            "Push through your front foot to stand, then step your back foot forward.",
            "Continue stepping forward, alternating legs."
        ],
        "why": "Builds leg strength while you move across the room instead of staying still.",
        "mistakes": [
            "Letting your front knee travel too far past your toes.",
            "Taking steps too short, which makes the move less effective.",
            "Leaning your upper body too far forward."
        ],
        "tip": "Make sure you have a few steps of open space before you start."
    },
    "single_leg_glute_bridge": {
        "what": "Lift your hips up using just one leg while the other leg stays straight in the air.",
        "how": [
            "Lie on your back with one knee bent and foot flat on the floor.",
            "Stretch your other leg straight out, lifted in the air.",
            "Push through your planted heel to lift your hips up.",
            "Lower back down slowly, then switch legs."
        ],
        "why": "Builds extra strength and balance in your hips and bottom muscles, one side at a time.",
        "mistakes": [
            "Letting your hips tilt sideways instead of staying level.",
            "Pushing through your toes instead of your heel.",
            "Rushing the movement instead of lifting with control."
        ],
        "tip": "Keep your raised leg in line with your body instead of letting it drift."
    },
    "lateral_lunge": {
        "what": "Step out to the side and bend that knee, like you're dodging something.",
        "how": [
            "Stand with your feet together.",
            "Take a big step out to one side.",
            "Bend that knee and push your hips back, keeping the other leg straight.",
            "Push off that foot to return to standing, then switch sides."
        ],
        "why": "Builds strength in your legs in a side-to-side direction, which everyday squats don't cover.",
        "mistakes": [
            "Letting the bent knee cave inward instead of staying over your foot.",
            "Rounding your back instead of staying upright.",
            "Taking a step too small to really feel the stretch and effort."
        ],
        "tip": "Keep your toes pointed forward the whole time, even as you step sideways."
    },
    "sumo_squat": {
        "what": "Squat down with your feet spread wide and toes pointed out, like a sumo wrestler.",
        "how": [
            "Stand with your feet wider than shoulder-width and toes turned out.",
            "Bend your knees and lower into a deep squat.",
            "Keep your chest up and back straight.",
            "Push through your feet to stand back up."
        ],
        "why": "Works your legs and inner thighs in a slightly different way than a regular squat.",
        "mistakes": [
            "Letting your knees cave inward instead of tracking over your toes.",
            "Leaning your chest too far forward.",
            "Not squatting low enough to feel it working."
        ],
        "tip": "Imagine you're trying to keep a beach ball squeezed between your knees the whole time."
    },
    "bodyweight_good_morning": {
        "what": "Bend forward from your hips with a flat back, like you're taking a bow.",
        "how": [
            "Stand with your feet hip-width apart and hands lightly behind your head.",
            "Keep a soft bend in your knees.",
            "Bend forward from your hips, keeping your back flat, until your body is close to parallel with the floor.",
            "Push your hips forward to stand back up."
        ],
        "why": "Strengthens your lower back and the back of your legs.",
        "mistakes": [
            "Rounding your back instead of keeping it flat.",
            "Bending from your waist instead of from your hips.",
            "Standing up too fast instead of with control."
        ],
        "tip": "Pretend you're trying to keep a broomstick flat along your back the whole time."
    },
    "plank": {
        "what": "Hold your body stiff and straight, like a board, propped up on your forearms and toes.",
        "how": [
            "Get into a push-up position but rest on your forearms instead of your hands.",
            "Make a straight line from your head to your heels.",
            "Tighten your tummy muscles and keep breathing.",
            "Hold still for the time given."
        ],
        "why": "Builds strength all through your middle, which helps with posture and balance.",
        "mistakes": [
            "Letting your hips sag down toward the floor.",
            "Letting your hips poke up too high in the air.",
            "Holding your breath instead of breathing steadily."
        ],
        "tip": "Picture a broomstick balanced along your back from head to heels — don't let it roll off."
    },
    "hollow_body_hold": {
        "what": "Lie on your back and lift your arms and legs slightly, making a curved banana shape.",
        "how": [
            "Lie on your back with your arms stretched overhead.",
            "Press your lower back firmly into the floor.",
            "Lift your arms and legs a few inches off the floor.",
            "Hold this curved shape still for the time given."
        ],
        "why": "Builds strength in your belly muscles and teaches your body to stay steady.",
        "mistakes": [
            "Letting your lower back lift off the floor.",
            "Lifting your legs so high that you lose the curve.",
            "Holding your breath instead of breathing steadily."
        ],
        "tip": "If this is too hard, bend your knees and keep your feet closer to the floor."
    },
    "russian_twist": {
        "what": "Sit back slightly and twist side to side, like turning a steering wheel.",
        "how": [
            "Sit on the floor with your knees bent and lean back slightly.",
            "Lift your feet a little off the floor if you can.",
            "Clasp your hands together and twist to touch the floor on one side.",
            "Twist to the other side and keep alternating."
        ],
        "why": "Strengthens the muscles along the sides of your middle.",
        "mistakes": [
            "Rounding your back instead of staying tall while leaning back.",
            "Moving so fast that you lose control of the twist.",
            "Twisting only your arms instead of your whole upper body."
        ],
        "tip": "Keep your feet down on the floor at first if lifting them feels too hard."
    },
    "bicycle_crunch": {
        "what": "Lie on your back and pedal your legs while twisting side to side, like riding an upside-down bike.",
        "how": [
            "Lie on your back with your hands lightly behind your head.",
            "Lift your knees and bring one knee toward your chest.",
            "Twist to bring the opposite elbow toward that knee.",
            "Switch sides in a smooth pedaling motion."
        ],
        "why": "Works your belly muscles from multiple directions at once.",
        "mistakes": [
            "Pulling hard on your neck with your hands.",
            "Moving so fast that the twisting motion disappears.",
            "Letting your lower back arch up off the floor."
        ],
        "tip": "Slow down and focus on really twisting your shoulder toward your knee."
    },
    "straight_leg_raise": {
        "what": "Lie on your back and lift both straight legs up toward the ceiling, then lower them slowly.",
        "how": [
            "Lie on your back with your legs straight.",
            "Lift both legs up until they point toward the ceiling.",
            "Lower them slowly back down.",
            "Stop just before your feet touch the floor, then lift again."
        ],
        "why": "Strengthens your lower belly muscles.",
        "mistakes": [
            "Letting your lower back arch up off the floor.",
            "Lowering your legs too fast instead of slow and controlled.",
            "Letting your feet touch the floor between reps."
        ],
        "tip": "Keep your lower back pressed flat against the floor the whole time."
    },
    "side_plank": {
        "what": "Hold your body stiff and straight on your side, propped up on one forearm.",
        "how": [
            "Lie on your side and prop yourself up on one forearm.",
            "Stack your feet on top of each other.",
            "Lift your hips up so your body forms a straight line.",
            "Hold still, then switch sides."
        ],
        "why": "Strengthens the muscles along the sides of your middle, which helps with balance.",
        "mistakes": [
            "Letting your hips sink down toward the floor.",
            "Letting your top shoulder roll forward.",
            "Forgetting to do both sides evenly."
        ],
        "tip": "Stack your shoulder directly over your elbow before you lift your hips."
    },
    "worlds_greatest_stretch": {
        "what": "Step into a deep lunge and twist your body open, like you're unwrapping a present.",
        "how": [
            "Step forward into a deep lunge.",
            "Place your front hand on the floor next to your front foot.",
            "Twist your other arm up toward the ceiling, opening your chest.",
            "Straighten your front leg for a stretch, then switch sides."
        ],
        "why": "Loosens up your hips, legs, and back all in one smooth move.",
        "mistakes": [
            "Rushing through the steps instead of holding each part for a moment.",
            "Letting your front knee cave inward instead of staying steady.",
            "Forgetting to switch and stretch the other side."
        ],
        "tip": "Move slowly through each part — there's no need to rush a stretch."
    },
    "deep_squat_hold": {
        "what": "Squat down low and just sit there, holding the position.",
        "how": [
            "Stand with your feet shoulder-width apart.",
            "Squat down low, keeping your heels flat on the floor.",
            "Rest your elbows gently against the inside of your knees.",
            "Hold the position, keeping your chest lifted."
        ],
        "why": "Loosens up your hips and ankles, and is a great way to rest between activities.",
        "mistakes": [
            "Letting your heels lift up off the floor.",
            "Rounding your back instead of keeping your chest lifted.",
            "Forcing yourself down too fast instead of easing in gently."
        ],
        "tip": "If your heels keep lifting, try placing a small rolled towel under them."
    },
    "pigeon_pose": {
        "what": "Sit with one leg bent in front of you and the other stretched behind, like a resting pigeon.",
        "how": [
            "Start on your hands and knees.",
            "Bring one knee forward and let that shin rest at an angle in front of you.",
            "Stretch your other leg straight out behind you.",
            "Lower your hips down and hold still, then switch sides."
        ],
        "why": "Loosens up tight hips, which often get stiff from sitting.",
        "mistakes": [
            "Forcing your hips down too fast instead of easing in slowly.",
            "Letting your back leg twist instead of pointing straight back.",
            "Forgetting to switch and stretch the other side."
        ],
        "tip": "Stay higher up on your hands at first — you can sink lower as your hips loosen over time."
    },
    "spinal_twist": {
        "what": "Lie on your back and let your knee fall across your body for a gentle twist.",
        "how": [
            "Lie on your back with your legs straight.",
            "Bring one knee up toward your chest.",
            "Gently guide that knee across your body toward the floor.",
            "Stretch your opposite arm out to the side and hold, then switch sides."
        ],
        "why": "Gently loosens up your back and feels relaxing.",
        "mistakes": [
            "Forcing the knee down too far instead of letting it settle naturally.",
            "Holding your breath instead of breathing slowly.",
            "Forgetting to switch and stretch the other side."
        ],
        "tip": "Let gravity do the work — relax and let your knee sink down on its own."
    },
    "doorway_pec_stretch": {
        "what": "Rest your arms on a doorframe and lean forward gently to stretch your chest.",
        "how": [
            "Stand in a doorway.",
            "Place your forearms on the door frame at shoulder height.",
            "Gently lean your body forward through the doorway.",
            "Hold still until you feel a comfortable stretch."
        ],
        "why": "Loosens up a chest and shoulders that get tight from sitting at a desk all day.",
        "mistakes": [
            "Leaning so far forward that it hurts instead of just stretches.",
            "Holding your breath instead of breathing normally.",
            "Letting your shoulders shrug up toward your ears."
        ],
        "tip": "Ease in slowly — you should feel a gentle pull, never sharp pain."
    },
    "downdog_calf_stretch": {
        "what": "Make an upside-down V shape with your body and pedal your feet to stretch your calves.",
        "how": [
            "Get into an upside-down V shape with your hands and feet on the floor.",
            "Press one heel down toward the floor.",
            "Hold for a couple seconds, then switch to the other foot.",
            "Keep alternating in a gentle pedaling motion."
        ],
        "why": "Loosens up the back of your lower legs.",
        "mistakes": [
            "Bending your knees too much instead of keeping legs mostly straight.",
            "Rushing through instead of holding each side for a moment.",
            "Letting your hips drop down low instead of staying lifted."
        ],
        "tip": "Bend the knee of the leg you're not stretching to make the move more comfortable."
    },
    "no_jump_burpee": {
        "what": "Squat down, kick your feet back, do a push-up, then stand back up — no jumping needed.",
        "how": [
            "Start standing, then place your hands on the floor.",
            "Step your feet back so you're in a push-up position.",
            "Do one push-up, then step your feet forward again.",
            "Stand back up to finish the move."
        ],
        "why": "Works your whole body and gets your heart pumping, without any jumping.",
        "mistakes": [
            "Letting your hips sag during the push-up part.",
            "Rushing so much that your form falls apart.",
            "Skipping the push-up instead of doing a full one."
        ],
        "tip": "Move at your own pace — this works just as well done slowly as done fast."
    },
    "mountain_climber": {
        "what": "Hold a push-up position and drive your knees toward your chest quickly, one at a time.",
        "how": [
            "Get into a push-up position with your arms straight.",
            "Drive one knee toward your chest.",
            "Quickly switch and drive the other knee forward.",
            "Keep alternating at a steady pace."
        ],
        "why": "Gets your heart pumping while also working your arms and middle.",
        "mistakes": [
            "Letting your hips bounce up and down instead of staying level.",
            "Letting your hands drift too far forward.",
            "Going so fast that your form falls apart."
        ],
        "tip": "Slow down if you feel wobbly — a controlled pace still works great."
    },
    "high_knees": {
        "what": "Run in place, lifting your knees up high with each step.",
        "how": [
            "Stand tall with your feet hip-width apart.",
            "Run in place, driving one knee up to hip height.",
            "Quickly switch to the other knee.",
            "Pump your arms and keep a fast, steady rhythm."
        ],
        "why": "Gets your heart pumping fast and works your legs at the same time.",
        "mistakes": [
            "Leaning back too far instead of staying upright.",
            "Barely lifting your knees instead of bringing them up high.",
            "Landing flat-footed and heavy instead of light on your toes."
        ],
        "tip": "Pretend you're running through tall grass and need to lift your knees to clear it."
    },
    "skater_jump": {
        "what": "Hop side to side on one foot at a time, like a speed skater.",
        "how": [
            "Stand on one leg with a slight bend in your knee.",
            "Push off and leap sideways onto your other foot.",
            "Land softly with a slight knee bend.",
            "Push off again and leap back the other way."
        ],
        "why": "Builds balance and leg strength while getting your heart pumping.",
        "mistakes": [
            "Landing stiff-legged instead of bending your knee to absorb the landing.",
            "Looking down at your feet instead of ahead.",
            "Jumping a distance that's too far for your comfort level."
        ],
        "tip": "Start with small hops and make them bigger only once you feel steady."
    },
    "plank_to_downdog": {
        "what": "Move between a flat board position and an upside-down V shape.",
        "how": [
            "Start in a push-up position with your arms straight.",
            "Push your hips up and back into an upside-down V shape.",
            "Hold for a moment.",
            "Flow back forward into the straight board position."
        ],
        "why": "Gets your heart rate up gently while also stretching your body.",
        "mistakes": [
            "Rushing through the movement instead of flowing smoothly.",
            "Letting your hips sag in the board position.",
            "Forgetting to breathe along with the movement."
        ],
        "tip": "Match each movement to a breath — push up and back as you breathe out."
    },
    "speed_squat": {
        "what": "Do squats as quickly as you can while still doing them correctly.",
        "how": [
            "Stand with your feet shoulder-width apart.",
            "Squat down quickly until your thighs are about flat.",
            "Stand back up quickly to full height.",
            "Repeat right away at a fast pace."
        ],
        "why": "Builds leg strength and gets your heart pumping at the same time.",
        "mistakes": [
            "Going so fast that you stop squatting low enough.",
            "Letting your knees cave inward to keep up the pace.",
            "Forgetting to fully stand up straight between reps."
        ],
        "tip": "If your form starts slipping, slow down — good squats beat fast sloppy ones."
    },
    "archer_push_up": {
        "what": "Do a push-up while leaning your weight to one side, like pulling back a bow and arrow.",
        "how": [
            "Get into a push-up position with your hands wider than usual.",
            "Lower your chest toward one hand while keeping your other arm straight out to the side.",
            "Push back up to the starting position.",
            "Repeat, leaning toward the other hand next time."
        ],
        "why": "Builds a lot of strength in one arm at a time, preparing you for harder moves.",
        "mistakes": [
            "Letting your hips sag instead of staying in a straight line.",
            "Not lowering far enough toward the working hand.",
            "Rushing through instead of controlling the lower and push."
        ],
        "tip": "Make sure you can already do regular push-ups comfortably before trying this one."
    },
    "pseudo_planche_push_up": {
        "what": "Do a push-up with your hands turned backward and your shoulders leaning way forward.",
        "how": [
            "Place your hands facing backward at about hip level.",
            "Lean your shoulders forward, past your wrists.",
            "Bend your elbows to lower your chest while keeping that forward lean.",
            "Push back up, keeping the lean the whole time."
        ],
        "why": "Builds serious strength in your shoulders and arms.",
        "mistakes": [
            "Losing the forward lean partway through the move.",
            "Going too fast instead of staying slow and controlled.",
            "Trying this before you're ready for it — it needs strong wrists."
        ],
        "tip": "Practice the lean by itself, without lowering down, until it feels stable."
    },
    "typewriter_push_up": {
        "what": "Lower into a wide push-up, then shift your weight side to side like an old typewriter.",
        "how": [
            "Lower into the bottom of a wide push-up.",
            "Shift your weight across to one hand.",
            "Push up on that arm while keeping the other arm straight.",
            "Shift back to the other side and repeat."
        ],
        "why": "Builds strength and control in each arm individually.",
        "mistakes": [
            "Letting your hips sag during the shift.",
            "Rushing the side-to-side shift instead of moving with control.",
            "Not lowering deep enough at the start."
        ],
        "tip": "Move slowly — the sideways shift is the hardest part, so don't rush it."
    },
    "plyometric_push_up": {
        "what": "Push up so hard and fast that your hands leave the floor.",
        "how": [
            "Get into a push-up position.",
            "Lower your chest toward the floor.",
            "Push up explosively so your hands lift off the ground.",
            "Land softly with bent elbows and lower right into the next rep."
        ],
        "why": "Builds power and speed in your arms and chest.",
        "mistakes": [
            "Landing stiff-armed instead of with soft, bent elbows.",
            "Not pushing hard enough for your hands to actually leave the floor.",
            "Rushing into the next rep without controlling the landing first."
        ],
        "tip": "Make sure regular push-ups feel easy before adding this explosive version."
    },
    "wall_handstand_hold": {
        "what": "Kick up into a handstand against a wall and hold still, upside down.",
        "how": [
            "Start facing away from a wall in a kneeling position.",
            "Kick one leg up and walk your hands back until your feet rest against the wall.",
            "Stack your wrists, elbows, and shoulders in a straight line.",
            "Hold the position, pressing the floor away with your hands."
        ],
        "why": "Builds serious shoulder and arm strength, plus a fun new skill.",
        "mistakes": [
            "Letting your back arch instead of staying straight.",
            "Holding your breath instead of breathing steadily.",
            "Trying this without a spotter or safe space the first few times."
        ],
        "tip": "Practice near a wall with someone nearby until you feel confident and steady."
    },
    "assisted_one_arm_push_up": {
        "what": "Do a push-up on one hand while your other hand rests lightly on something low for support.",
        "how": [
            "Get into a push-up position with one hand on the floor and the other resting on a low support, like a book.",
            "Keep your body square and facing the floor.",
            "Lower with control on your main arm.",
            "Push back up, then switch arms."
        ],
        "why": "Builds toward doing a full push-up on just one arm.",
        "mistakes": [
            "Letting your body twist to one side instead of staying square.",
            "Relying too much on the support hand instead of your working arm.",
            "Rushing through instead of lowering with control."
        ],
        "tip": "Use a taller support at first, and a lower one as you get stronger."
    },
    "assisted_pistol_squat": {
        "what": "Squat all the way down on one leg while holding something for balance.",
        "how": [
            "Hold onto something sturdy for balance, like a doorframe.",
            "Stand on one leg with the other leg stretched out in front of you.",
            "Slowly squat down as low as you can on the standing leg.",
            "Push back up to standing, then switch legs."
        ],
        "why": "Builds serious strength and balance in one leg at a time.",
        "mistakes": [
            "Letting your standing knee cave inward.",
            "Rushing down instead of lowering with control.",
            "Relying too heavily on your hands instead of your leg."
        ],
        "tip": "Hold something sturdy at first, and use less and less support as you get stronger."
    },
    "plyometric_lunge": {
        "what": "Lunge down, then jump and switch your legs in the air.",
        "how": [
            "Step into a lunge with one foot forward.",
            "Jump up, switching your legs in mid-air.",
            "Land softly in a lunge with the opposite leg forward.",
            "Immediately continue into the next jump."
        ],
        "why": "Builds powerful legs and gets your heart pumping fast.",
        "mistakes": [
            "Landing stiff-legged instead of bending your knees to absorb impact.",
            "Losing your balance because the jump is too big.",
            "Forgetting to land softly with control before the next jump."
        ],
        "tip": "Start with small, slow jumps and build up speed once you feel steady."
    },
    "single_leg_good_morning": {
        "what": "Stand on one leg and bend forward, lifting your other leg straight out behind you.",
        "how": [
            "Stand on one leg with a slight bend in the knee.",
            "Put your hands lightly behind your head.",
            "Bend forward from your hips while your other leg lifts straight out behind you.",
            "Push back up to standing, then switch legs."
        ],
        "why": "Builds balance along with strength in your legs and lower back.",
        "mistakes": [
            "Rounding your back instead of keeping it flat.",
            "Wobbling out of control instead of moving slowly.",
            "Letting your standing knee lock out stiffly."
        ],
        "tip": "Practice next to a wall or chair you can lightly touch if you lose your balance."
    },
    "shrimp_squat": {
        "what": "Squat all the way down on one leg while holding your other foot behind you.",
        "how": [
            "Stand on one leg and hold your other foot up behind you with your hand.",
            "Slowly lower your back knee toward the floor.",
            "Keep your balance on the standing leg the whole way down.",
            "Push back up to standing, then switch legs."
        ],
        "why": "Builds a huge amount of strength and balance in one leg at a time.",
        "mistakes": [
            "Rushing down instead of lowering with full control.",
            "Letting your standing knee cave inward.",
            "Losing your grip on your back foot, which throws off your balance."
        ],
        "tip": "Try this near a wall at first in case you need a hand to steady yourself."
    },
    "broad_jump": {
        "what": "Jump forward as far as you can, then land softly.",
        "how": [
            "Stand with your feet shoulder-width apart.",
            "Swing your arms back and bend your knees.",
            "Explode forward, jumping as far as you can.",
            "Land softly with bent knees, sinking into a squat."
        ],
        "why": "Builds explosive leg power.",
        "mistakes": [
            "Landing stiff-legged instead of bending your knees to absorb the landing.",
            "Looking down instead of ahead while jumping.",
            "Not leaving enough open space to land safely."
        ],
        "tip": "Make sure you have a long, clear, soft space in front of you before jumping."
    },
    "sprint_intervals": {
        "what": "Run as fast as you possibly can for a short burst, then rest, and repeat.",
        "how": [
            "Pick a safe, open space to run.",
            "Sprint at your fastest possible speed for 20 seconds.",
            "Slow down and rest for 10 seconds.",
            "Repeat the sprint-and-rest pattern for all the rounds."
        ],
        "why": "Builds speed and gets your heart and lungs working hard.",
        "mistakes": [
            "Not actually resting during the rest periods.",
            "Starting too fast and running out of energy partway through.",
            "Sprinting on an uneven or unsafe surface."
        ],
        "tip": "Pick a flat, clear path ahead of time so you can focus on running, not watching your feet."
    },
    "straddle_v_up": {
        "what": "Lie on your back with legs spread wide, then sit up and reach for your toes.",
        "how": [
            "Lie on your back with your arms stretched overhead and legs spread wide.",
            "Lift your upper body and legs up at the same time.",
            "Reach your hands toward your feet at the top.",
            "Lower back down slowly and with control."
        ],
        "why": "Builds a lot of strength in your belly muscles.",
        "mistakes": [
            "Using a fast jerky motion to sit up instead of a controlled lift.",
            "Rushing the lowering part instead of taking your time.",
            "Letting your legs come together instead of staying spread."
        ],
        "tip": "Lower down slowly, taking about three seconds — that's where most of the work happens."
    },
    "l_sit_hold": {
        "what": "Sit on the floor and push your whole body up off the ground with just your hands.",
        "how": [
            "Sit on the floor with your legs stretched out in front of you.",
            "Place your hands flat on the floor beside your hips.",
            "Press down hard to lift your whole body off the floor.",
            "Hold the position with your legs out straight."
        ],
        "why": "Builds incredible strength in your arms and belly muscles.",
        "mistakes": [
            "Letting your shoulders shrug up toward your ears.",
            "Bending your knees when you don't need to yet.",
            "Holding your breath instead of breathing steadily."
        ],
        "tip": "If holding your legs straight is too hard right now, tuck your knees in instead."
    },
    "pike_walk_out": {
        "what": "Walk your hands down to the floor until you're in a stiff board shape, then walk back up.",
        "how": [
            "Stand with your feet hip-width apart.",
            "Walk your hands down your legs and onto the floor.",
            "Walk your hands forward until your body forms a straight line, like a board.",
            "Walk your hands back toward your feet and stand back up."
        ],
        "why": "Builds strength in your belly muscles and shoulders together.",
        "mistakes": [
            "Letting your hips sag once you reach the straight position.",
            "Rushing through instead of walking your hands slowly.",
            "Bending your knees a lot to make it easier instead of keeping them straighter."
        ],
        "tip": "Take small steps with your hands — there's no rush to get all the way out."
    },
    "tuck_to_straight_leg_raise": {
        "what": "Lie on your back, pull your knees in, then straighten your legs up high.",
        "how": [
            "Lie on your back with your arms stretched overhead, pressing into the floor.",
            "Pull your knees in toward your chest.",
            "Straighten your legs up toward the ceiling.",
            "Lower your straight legs slowly, stopping just above the floor."
        ],
        "why": "Builds strength in your lower belly muscles.",
        "mistakes": [
            "Letting your lower back lift off the floor.",
            "Lowering your legs too fast instead of slow and controlled.",
            "Letting your legs touch the floor between reps."
        ],
        "tip": "Keep your lower back pressed flat against the floor the entire time."
    },
    "hollow_body_rock": {
        "what": "Hold the curved banana shape and gently rock forward and backward.",
        "how": [
            "Lie on your back and lift into the curved hollow shape, arms and legs raised.",
            "Gently rock your body forward.",
            "Gently rock back the other way.",
            "Keep rocking smoothly without losing the curved shape."
        ],
        "why": "Builds strength and control in your belly muscles.",
        "mistakes": [
            "Letting your back arch instead of staying curved.",
            "Rocking so hard that you lose the shape completely.",
            "Holding your breath instead of breathing steadily."
        ],
        "tip": "If you feel your back arching, that's the signal to stop and reset the curve."
    },
    "planche_lean": {
        "what": "Hold a stiff board position on straight arms and lean your body forward over your hands.",
        "how": [
            "Start in a straight-arm board position.",
            "Slowly shift your weight forward over your wrists.",
            "Keep your whole body rigid and straight.",
            "Hold the forward lean, then ease back to start."
        ],
        "why": "Builds a huge amount of strength in your shoulders and wrists.",
        "mistakes": [
            "Letting your hips sag instead of staying in a straight line.",
            "Leaning so far forward that your wrists feel strained.",
            "Rushing into a big lean before you're ready for it."
        ],
        "tip": "Start with a small lean and only go further forward as it feels comfortable."
    },
    "pancake_stretch": {
        "what": "Sit with your legs spread wide and fold forward, flat like a pancake.",
        "how": [
            "Sit on the floor with your legs spread wide apart.",
            "Keep your back flat.",
            "Lean forward from your hips, walking your hands along the floor.",
            "Relax and breathe deeply into the stretch."
        ],
        "why": "Loosens up your inner legs and hips.",
        "mistakes": [
            "Forcing yourself down too far instead of easing in gently.",
            "Holding your breath instead of breathing slowly.",
            "Rounding your back instead of keeping it flat."
        ],
        "tip": "Never force this stretch — let your breathing relax you deeper over time."
    },
    "bodyweight_jefferson_curl": {
        "what": "Stand tall and slowly curl down one piece of your back at a time, like a wave.",
        "how": [
            "Stand with your feet together.",
            "Starting from your head, curl your chin to your chest.",
            "Keep curling down through your upper back, then your lower back, until you're hanging forward with your arms relaxed.",
            "Slowly uncurl back up, starting from your lower back."
        ],
        "why": "Loosens up your whole back, one section at a time.",
        "mistakes": [
            "Rushing through instead of moving slowly, piece by piece.",
            "Bending your knees a lot instead of keeping them mostly straight.",
            "Bouncing at the bottom instead of hanging relaxed."
        ],
        "tip": "Take about five slow seconds to curl down and five more to come back up."
    },
    "front_split_prep": {
        "what": "Kneel in a low lunge and slide your front foot forward to stretch toward a split.",
        "how": [
            "Kneel down in a low lunge with one foot forward.",
            "Use your hands on the floor for support.",
            "Slowly slide your front foot further forward.",
            "Sink down as far as feels comfortable and hold."
        ],
        "why": "Loosens up your hips and legs over time.",
        "mistakes": [
            "Sliding forward too fast instead of slow and gradual.",
            "Forcing yourself into pain instead of stopping at a gentle stretch.",
            "Forgetting to switch and stretch the other side."
        ],
        "tip": "This takes weeks or months to improve — a tiny bit of progress each time is enough."
    },
    "cossack_squat": {
        "what": "Stand wide and squat down on one leg while the other leg stays straight out to the side.",
        "how": [
            "Stand in a wide stance with your toes pointed slightly out.",
            "Shift your weight onto one leg.",
            "Squat down deep on that leg while your other leg stays straight out to the side.",
            "Push back up to the middle, then switch sides."
        ],
        "why": "Loosens up your hips and builds leg strength at the same time.",
        "mistakes": [
            "Letting your heel lift off the floor on the squatting leg.",
            "Rushing the shift from side to side.",
            "Leaning your upper body too far forward."
        ],
        "tip": "Hold something sturdy nearby at first if your balance feels shaky."
    },
    "shoulder_cars": {
        "what": "Move your arm through every direction it can go, like drawing a giant circle with your whole shoulder.",
        "how": [
            "Stand tall and hold one arm firmly against your side.",
            "With your other arm, slowly lift it forward and up overhead.",
            "Continue the circle by sweeping the arm behind your body.",
            "Complete the circle back to the start, then switch arms."
        ],
        "why": "Keeps your shoulders moving well through their full range.",
        "mistakes": [
            "Moving too fast instead of slow and controlled.",
            "Letting your back arch to help the arm move further.",
            "Skipping parts of the circle instead of completing the whole range."
        ],
        "tip": "Move as slowly as you can — the slower you go, the more it helps your shoulder."
    },
    "wrist_prep": {
        "what": "Move your wrists and fingers through different stretches to wake them up.",
        "how": [
            "Get on your hands and knees.",
            "Make slow circles with your wrists in both directions.",
            "Spread and curl your fingers slowly several times.",
            "Gently lean your weight forward and back over your hands to stretch them."
        ],
        "why": "Gets your wrists ready for moves that put extra weight on your hands.",
        "mistakes": [
            "Skipping this before hand-balancing moves like handstands.",
            "Moving too fast instead of slow and gentle.",
            "Pushing through pain instead of stopping at a comfortable stretch."
        ],
        "tip": "Spend a couple of minutes here before any move that leans hard on your hands."
    },
    "full_burpee": {
        "what": "Squat down, kick back to a board shape, do a push-up, jump your feet in, then jump up high.",
        "how": [
            "Start standing, then squat down and place your hands on the floor.",
            "Kick your feet back into a push-up position and do one push-up.",
            "Jump your feet back up to your hands.",
            "Explode upward into a jump with your arms overhead."
        ],
        "why": "Works your entire body and gets your heart pumping hard.",
        "mistakes": [
            "Letting your hips sag during the push-up part.",
            "Skipping the push-up to go faster.",
            "Landing the jump stiff-legged instead of bending your knees."
        ],
        "tip": "Slow down and do each part fully — a slower complete burpee beats a fast sloppy one."
    },
    "tabata_mountain_climber": {
        "what": "Do mountain climbers as fast as you can for short bursts, with quick rests in between.",
        "how": [
            "Get into a push-up position with your arms straight.",
            "Drive your knees toward your chest as fast as you can, alternating legs.",
            "Go at top speed for 20 seconds.",
            "Rest for exactly 10 seconds, then repeat for all the rounds."
        ],
        "why": "Pushes your heart and lungs hard in short, intense bursts.",
        "mistakes": [
            "Letting your hips bounce up and down instead of staying level.",
            "Skipping the rest periods instead of using them to recover.",
            "Letting your form fall apart for the sake of speed."
        ],
        "tip": "It's okay to slow down slightly if your form starts slipping — staying steady matters more than raw speed."
    },
    "tuck_jump": {
        "what": "Jump up high and pull both knees up to your chest in the air.",
        "how": [
            "Stand with your feet hip-width apart.",
            "Dip down into a small squat.",
            "Explode upward, pulling both knees toward your chest at the top.",
            "Land softly with bent knees and reset for the next jump."
        ],
        "why": "Builds explosive power in your legs.",
        "mistakes": [
            "Landing stiff-legged instead of bending your knees to absorb impact.",
            "Not pulling your knees high enough to really feel the move.",
            "Rushing into the next jump before fully landing and resetting."
        ],
        "tip": "Focus on landing soft and quiet — that's the sign you're controlling the move well."
    },
    "tuck_jump_burpee": {
        "what": "Do a burpee, but instead of just jumping up, pull your knees to your chest at the top.",
        "how": [
            "Start standing, then place your hands on the floor and kick back to a board shape.",
            "Do one push-up, then jump your feet forward.",
            "Explode upward, pulling both knees to your chest at the peak of the jump.",
            "Land softly with bent knees and flow right into the next rep."
        ],
        "why": "Combines a full-body move with an explosive jump for extra heart-pumping effort.",
        "mistakes": [
            "Letting your hips sag during the push-up part.",
            "Landing the jump stiff-legged instead of with bent knees.",
            "Rushing so much that the push-up gets skipped or sloppy."
        ],
        "tip": "Make sure you're comfortable with a full burpee and a tuck jump separately before combining them."
    },
    "broad_jump_consecutive": {
        "what": "Do several big jumps forward in a row without stopping in between.",
        "how": [
            "Stand with your feet shoulder-width apart.",
            "Swing your arms back, bend your knees, and jump forward as far as you can.",
            "Land with bent knees and immediately load into the next jump.",
            "Repeat for the number of jumps in a row."
        ],
        "why": "Builds explosive leg power and teaches your body to recover quickly between efforts.",
        "mistakes": [
            "Pausing too long between jumps instead of flowing into the next one.",
            "Landing stiff-legged instead of bending your knees.",
            "Not leaving enough open space to land safely for every jump."
        ],
        "tip": "Pick a long, clear stretch of space before you start so you're not cut short mid-jump."
    },
    "shuttle_run": {
        "what": "Sprint to a marker, touch it, then sprint back, over and over.",
        "how": [
            "Set up two markers a set distance apart.",
            "Sprint from one marker to the other and touch it.",
            "Sprint back to the starting marker and touch it.",
            "Keep repeating for the number of lengths in a round, then rest before the next round."
        ],
        "why": "Builds speed along with the ability to change direction quickly.",
        "mistakes": [
            "Slowing down too early instead of sprinting through each marker.",
            "Turning too sharply without slowing down a little first, which risks a slip.",
            "Skipping the rest between rounds instead of using it to recover."
        ],
        "tip": "Practice on a surface with good grip so quick turns feel safe."
    }
};

// ── How hard today should be ────────────────────────────────────────────────
//
// The app asks because it genuinely cannot know. A completion records a user,
// a date and an exercise key — nothing about whether it was hard, whether it
// was finished comfortably, or whether the person has a knee that decides
// these things for them. Difficulty used to escalate on its own once someone
// had finished fourteen missions, which treated being consistent as evidence
// of being ready for more, and those are different facts about a person.
//
// Every option is worth exactly the same XP. The moment a harder choice pays
// better it stops being a question about today and becomes something you are
// losing by not picking.

var _effortBusy = false;

function renderEffortChoice(daily) {
    var wrap = document.getElementById('daily-effort');
    var optionsWrap = document.getElementById('daily-effort-options');
    var noteEl = document.getElementById('daily-effort-note');
    if (!wrap || !optionsWrap || !daily.effort) return;
    if (isGuest || !daily.effort.show) { wrap.hidden = true; return; }

    wrap.hidden = false;
    var effortNote = daily.effort.note || daily.effort.next_note || '';
    noteEl.hidden = !effortNote;
    noteEl.textContent = effortNote;

    optionsWrap.innerHTML = '';
    daily.effort.options.forEach(function (opt) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'effort-btn' + (opt.level === daily.effort.level ? ' is-on' : '');
        btn.setAttribute('role', 'radio');
        btn.setAttribute('aria-checked', String(opt.level === daily.effort.level));
        btn.title = opt.note;

        var label = document.createElement('span');
        label.className = 'effort-btn-label';
        label.textContent = opt.label;
        btn.appendChild(label);

        btn.addEventListener('click', function () { setEffort(opt.level); });
        optionsWrap.appendChild(btn);
    });
}

async function setEffort(level) {
    if (_effortBusy) return;
    _effortBusy = true;
    try {
        // The day this page is showing goes with the choice. If that day has
        // ended, the server changes nothing and says so (409 day_changed), and
        // the page moves to the new day -- a choice made on yesterday's page
        // must not reshape today's five, which nobody has seen yet.
        var result = await api('/api/daily/effort', 'PUT',
                               { level: level, mission_date: currentMissionDate });
        if (result && result.status === 409 && result.data &&
                result.data.error === 'day_changed') {
            await _showCurrentMission(result.data);
            return;
        }
        await loadDailyExercises();
        if (result && result.status === 200 && result.data &&
                result.data.applies === 'tomorrow' && result.data.message) {
            var kept = document.getElementById('daily-effort-note');
            if (kept) { kept.hidden = false; kept.textContent = result.data.message; }
        }
    } finally {
        _effortBusy = false;
    }
}


function renderDailyExercise(ex, isNext) {
    var row = document.createElement('div');
    row.className = 'daily-exercise-row' + (ex.completed ? ' daily-exercise-done' : '')
        + (isNext ? ' is-next' : '');

    // ── Exercise info (name + reps + how-to toggle) ──────────────────────────────
    var info = document.createElement('div');
    info.className = 'daily-exercise-info';

    var name = document.createElement('p');
    name.className = 'daily-exercise-name';
    name.textContent = ex.name; // textContent — never innerHTML

    // Category and prescription share one line. The category used to have a
    // pill on a line of its own, which cost 21px per row for a word most
    // people read once.
    var meta = document.createElement('span');
    meta.className = 'daily-exercise-meta';
    var catTag = document.createElement('span');
    catTag.className = 'daily-category-tag ' + (CATEGORY_PILL[ex.category] || '');
    catTag.textContent = ex.category.replace(/_/g, ' ');
    var metaText = document.createElement('span');
    metaText.className = 'daily-exercise-reps';
    metaText.textContent = ex.reps_or_duration;
    meta.appendChild(catTag);
    meta.appendChild(metaText);

    var howBtn = document.createElement('button');
    howBtn.className = 'btn-how-to';
    howBtn.textContent = 'How to do this';
    howBtn.setAttribute('aria-expanded', 'false');

    var coachLink = document.createElement('button');
    coachLink.className = 'btn-coach-link';
    coachLink.textContent = 'Exercise Tips';
    coachLink.addEventListener('click', function () { openExerciseModal(ex); });

    var linkRow = document.createElement('div');
    linkRow.className = 'exercise-link-row';
    linkRow.appendChild(howBtn);
    linkRow.appendChild(coachLink);

    // The illustration was only ever visible after tapping "How to do this",
    // so the mission read as a wall of text -- a poor showing for 90 drawings,
    // and hard going for the youngest users the app is built for. Showing it
    // inline makes the row scannable at a glance. It opens the same Exercise
    // Tips content as the button, because a picture is the thing a child taps.
    var thumbBtn = document.createElement('button');
    thumbBtn.type = 'button';
    thumbBtn.className = 'daily-exercise-thumb-btn';
    thumbBtn.setAttribute('aria-label', 'How to do ' + ex.name);
    thumbBtn.addEventListener('click', function () { openExerciseModal(ex); });

    var thumb = document.createElement('img');
    thumb.className = 'daily-exercise-thumb';
    // A completed exercise since removed from the library has no picture;
    // fall back to the app icon rather than a broken image.
    thumb.src = ex.image_url || '/static/icons/icon.svg';
    thumb.alt = '';               // decorative: the name sits right beside it
    thumb.loading = 'lazy';
    thumb.decoding = 'async';
    thumbBtn.appendChild(thumb);

    var infoText = document.createElement('div');
    infoText.className = 'daily-exercise-text';
    infoText.appendChild(name);
    infoText.appendChild(meta);

    // A movement borrowed from the level above. Said out loud, because a
    // harder exercise turning up unannounced reads as the app getting it
    // wrong rather than as progress.
    if ((ex.from_next_tier || ex.from_easier_tier) && isNext) {
        var flag = document.createElement('span');
        flag.className = 'daily-exercise-flag';
        flag.textContent = ex.from_next_tier
            ? 'A step up — from the next level'
            : 'A gentler one — from the level below';
        infoText.appendChild(flag);
    }

    // The optional bigger version. Never replaces the prescription above it:
    // the mission is complete either way, and this is an offer, so it reads
    // as one.
    if (ex.step_up && !ex.completed && isNext) {
        var more = document.createElement('button');
        more.type = 'button';
        more.className = 'daily-exercise-stepup';
        more.textContent = 'Want a little more? ' + ex.step_up;
        more.addEventListener('click', function () {
            meta.textContent = ex.step_up;
            more.remove();
        });
        infoText.appendChild(more);
    }

    // Progressive disclosure, and the reason it is safe: the how-to controls
    // are expanded on the exercise you are ABOUT TO DO, which is the one where
    // form and safety actually matter, and they cost 44px on one row instead
    // of on five. On the other four the illustration is still a button whose
    // label is "How to do <name>", so nothing is unreachable and nothing is
    // hidden from a beginner — the row for the movement in front of them is
    // always the expanded one, and it moves down as they work through it.
    // Appended to the ROW rather than the text column, so it gets the full
    // card width and sits on one line — nested inside the narrower column the
    // two chips wrapped and cost 94px instead of 44px.
    var showDetails = isNext && !ex.completed;

    info.appendChild(thumbBtn);
    info.appendChild(infoText);

    // ── "I did this" / Done button ───────────────────────────────────────────────────────────────
    var btn = document.createElement('button');
    if (ex.completed) {
        btn.textContent = '✓';
        btn.className   = 'btn-daily-done';
        btn.disabled    = true;
    } else {
        btn.textContent = 'I did this';
        btn.className   = 'btn-daily-complete';
        btn.onclick     = function () { handleCompleteExercise(ex.key, btn, row); };
    }

    // ── Expandable instructions ──────────────────────────────────────────────────────────────────
    var instrPanel = document.createElement('div');
    instrPanel.className = 'exercise-instructions';
    instrPanel.hidden = true;

    if (ex.image_url) {
        var img = document.createElement('img');
        img.src = ex.image_url;
        img.alt = ex.name;
        img.className = 'exercise-illustration';
        img.onerror = function () { this.style.display = 'none'; };
        instrPanel.appendChild(img);
    }

    var instrText = document.createElement('p');
    instrText.textContent = ex.instructions; // textContent — never innerHTML
    instrPanel.appendChild(instrText);

    howBtn.onclick = function () {
        var opening = instrPanel.hidden;
        instrPanel.hidden = !opening;
        howBtn.textContent = opening ? 'Hide' : 'How to do this';
        howBtn.setAttribute('aria-expanded', String(opening));
    };

    // The row is a column of at most three things: the main line (illustration,
    // name, prescription, button — always one line), then the how-to controls
    // and the instructions panel, which only exist on the exercise in front of
    // you and get the full card width when they do.
    var mainLine = document.createElement('div');
    mainLine.className = 'daily-exercise-main';
    mainLine.appendChild(info);
    mainLine.appendChild(btn);

    row.appendChild(mainLine);
    if (showDetails) row.appendChild(linkRow);
    row.appendChild(instrPanel); // wraps to full width via flex-wrap
    return row;
}

// Said out loud, beside the button, when a completion did not save.
//
// A failed completion used to put the button back exactly as it was and say
// nothing, so the screen looked as though the tap had never happened: on a
// real phone whose requests never reached the server, "I did this" appeared to
// respond and the mission sat at 0/5 with no hint why. role="alert" so a
// screen reader hears it too, not only somebody looking at the row.
function _showCompleteError(row, status) {
    if (!row) return;
    _clearCompleteError(row);
    var err = document.createElement('p');
    err.className = 'daily-complete-error';
    err.setAttribute('role', 'alert');
    err.textContent = status === 0
        ? 'Not saved — StreakFit could not be reached. Check your connection and tap "I did this" again.'
        : 'Not saved — something went wrong on our end. Tap "I did this" to try again.';
    row.appendChild(err);
}

function _clearCompleteError(row) {
    var old = row && row.querySelector('.daily-complete-error');
    if (old) old.remove();
}

async function handleCompleteExercise(key, btn, row) {
    btn.disabled = true;
    // A retry starts clean: the last attempt's error is about a request that
    // is no longer the one in flight.
    _clearCompleteError(row);

    if (isGuest) {
        // A guest page left open past midnight would otherwise count a tap on
        // yesterday's list towards today (D70). Check the day first; offline,
        // the tap counts locally as before.
        try {
            var fresh = await fetch('/api/demo/daily');
            if (fresh.ok) {
                var today = await fresh.json();
                var stillListed = today.exercises.some(function (ex) { return ex.key === key; });
                if (today.mission_date !== guestMissionDate || !stillListed) {
                    // The loader says "new day" only if the date really changed.
                    await loadDailyExercises();
                    return;
                }
            }
        } catch (e) { /* offline: count it on the device */ }
        btn.textContent = '✓';
        if (row) row.classList.add('completing');
        guestCompleted.add(key);
        // A guest doing the exact same thing as a registered user used to get
        // none of the response: no Rickie line, no confetti, not even on 5/5 --
        // the one moment that is supposed to make signing up feel worth it was
        // the weakest version of itself. There is no XP to report for a guest,
        // and showRickieReaction already omits that line when there is nothing
        // to say, so the moment lands without promising numbers we aren't
        // keeping for them.
        var guestDone = guestCompleted.size >= 5;
        showRickieReaction(_pickRickieLine(guestDone ? 'perfectMission' : 'missionComplete'),
                           { confetti: guestDone, celebrate: guestDone });
        if (guestDone) _rickieAnimCelebrate();
        if (guestDone) {
            currentRickieExpression = getRickieExpression({
                type: 'mission_complete', perfectMission: true
            });
        } else {
            currentRickieExpression = getRickieExpression({ type: 'mission_complete' });
        }
        _applyRickieExpression();
        setTimeout(function () { loadDailyExercises(); }, 480);
        return;
    }

    // Captured before the request: whether this user has never completed a
    // mission before, so a genuine first-ever completion gets its own line
    // rather than the generic pool.
    var wasFirstMissionEver = !!(currentUser && currentUser.total_missions === 0);

    // Not a tick yet. Nothing is done until the server says it is — the tick
    // and the completion flash belong to the confirmed result below, never to
    // the tap, or a request that fails reads as one that worked.
    btn.textContent = 'Saving…';

    var result = await api('/api/daily/' + key + '/complete', 'POST',
                           { mission_date: currentMissionDate });
    if (!result) return;

    if (result.status === 409 && result.data &&
            (result.data.error === 'day_changed' || result.data.error === 'mission_changed')) {
        await _showCurrentMission(result.data);
        return;
    }

    if (result.status === 200) {
        btn.textContent = '✓';
        if (row) row.classList.add('completing');
        var summary = _summarizeProgress(result.data);
        var isMilestoneMoment = result.data.completed_count === 5 || summary.leveledUp;
        var allowsReaction = _rickieAllowsReaction(isMilestoneMoment);
        // Whether Rickie reacts is decided by Rickie's mode alone -- never by
        // whether the completion happened to pay XP. `new_exercise` only pays
        // the first time ever, so from day 2 on a returning user earns 0 XP on
        // taps 1-4; gating the reaction on XP made Rickie silent for four of
        // every five taps, which is the opposite of a companion who is glad you
        // showed up. showRickieReaction() already hides the "+XP" line when
        // there is nothing to report, so a zero-XP completion still gets a line.
        if (allowsReaction) {
            var poolKey = 'missionComplete';
            var wasFirstMission = result.data.completed_count === 5 && wasFirstMissionEver;
            var wasPerfectMission = result.data.completed_count === 5;
            if (wasFirstMission) {
                poolKey = 'firstMission';
            } else if (wasPerfectMission) {
                poolKey = 'perfectMission';
            } else if (result.data.completed_count === 1) {
                // Someone just started moving today. Worth its own line.
                poolKey = 'firstMoveOfDay';
            }
            // Confetti only for the moments that have earned it: a full
            // mission or a level-up. It rides on the toast so it lands with
            // its own line rather than over whatever is currently showing.
            summary.confetti = wasPerfectMission || summary.leveledUp;
            showRickieReaction(_pickRickieLine(poolKey), summary);
            // All five done is the day's streak kept: Rickie hops for it.
            if (wasPerfectMission) _rickieAnimCelebrate();
            currentRickieExpression = getRickieExpression({
                type: 'mission_complete',
                firstMissionEver: wasFirstMission,
                leveledUp: summary.leveledUp,
                perfectMission: wasPerfectMission
            });
            _holdExpression(6000);
        } else {
            currentRickieExpression = 'neutral';
        }
        _applyRickieExpression();
        _applyCampfireUpdates(result.data.team_campfire_updates);
        _announceMilestones(result.data.milestones_unlocked);
        _announceFilters(result.data.filters_unlocked);
        // Let the flash animation play, then reload
        setTimeout(function () { loadDailyExercises(); }, 480);
    } else {
        btn.disabled    = false;
        btn.textContent = 'I did this';
        _showCompleteError(row, result.status);
    }
}

async function handleSkillLevelChange(value) {
    // Same rule as effort: the page names its day, and a day that has ended
    // changes nothing (409 day_changed) and shows the new day instead.
    var result = await api('/api/me', 'PATCH',
                           { skill_level: value, mission_date: currentMissionDate });
    if (!result) return;
    if (result.status === 409 && result.data && result.data.error === 'day_changed') {
        await _showCurrentMission(result.data);
        return;
    }
    // Reload either way — on failure, reverts the select to server value
    await loadDailyExercises();
}

async function loadChallenges() {
    var list = document.getElementById('challenges-list');
    if (!list) return;

    // Loading state: every other section on this page has one. Without it a
    // slow request leaves the last render on screen with no sign anything is
    // happening.
    list.innerHTML = '';
    var loading = document.createElement('div');
    loading.className = 'state-loading';
    var spinner = document.createElement('div');
    spinner.className = 'spinner';
    var loadingText = document.createElement('p');
    loadingText.textContent = 'Loading your side quests…';
    loading.appendChild(spinner);
    loading.appendChild(loadingText);
    list.appendChild(loading);

    var result = await api('/api/challenges');
    if (!result) return;                   // for the previous account

    list.innerHTML = ''; // safe: content added via createElement below

    // A failed fetch used to leave this section silently blank -- visually
    // identical to "you have no side quests", so a server error read as an
    // empty state and the user had nothing to retry.
    if (result.status !== 200) {
        var err = document.createElement('div');
        err.className = 'empty-state';

        var errText = document.createElement('p');
        errText.className = 'empty-sub';
        errText.textContent = "Couldn't load your side quests — try again in a moment.";
        err.appendChild(errText);

        var retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'btn-primary teams-retry-btn';
        retry.textContent = 'Retry';
        retry.addEventListener('click', function () { loadChallenges(); });
        err.appendChild(retry);

        list.appendChild(err);
        return;
    }

    var challenges = result.data;

    if (challenges.length === 0) {
        var empty = document.createElement('div');
        empty.className = 'empty-state';

        var icon = document.createElement('div');
        icon.className = 'empty-icon';
        icon.textContent = '🏆'; // 🏆

        var title = document.createElement('p');
        title.className = 'empty-title';
        title.textContent = 'No side quests yet';

        var sub = document.createElement('p');
        sub.className = 'empty-sub';
        sub.textContent = 'Add a daily habit you want to track — reading, meditation, cold showers.';

        empty.appendChild(icon);
        empty.appendChild(title);
        empty.appendChild(sub);
        list.appendChild(empty);
        return;
    }

    challenges.forEach(function (c) {
        list.appendChild(renderChallenge(c));
    });
}

function renderChallenge(c) {
    var today     = new Date().toISOString().slice(0, 10);
    var yesterday = new Date(Date.now() - 864e5).toISOString().slice(0, 10);
    var alreadyDone = c.last_check_in === today;
    var atRisk      = !alreadyDone && c.last_check_in === yesterday && c.current_streak > 0;

    var card = document.createElement('div');
    card.className = 'tchallenge-card';
    if (alreadyDone)          card.classList.add('done-today');
    else if (atRisk)          card.classList.add('at-risk');
    else if (c.current_streak > 0) card.classList.add('has-streak');

    var info = document.createElement('div');
    info.className = 'challenge-info';

    var title = document.createElement('p');
    title.className = 'tchallenge-title';
    title.textContent = (c.current_streak > 0 ? '🔥 ' : '') + c.title; // 🔥

    var streakRow = document.createElement('div');
    streakRow.className = 'streak-row';

    var current = document.createElement('span');
    current.className = 'streak-current';
    current.textContent = c.current_streak + ' day' + (c.current_streak !== 1 ? 's' : '');

    var best = document.createElement('span');
    best.textContent = 'Best: ' + c.longest_streak;

    var lastIn = document.createElement('span');
    if (atRisk) {
        lastIn.textContent = '⚠️ Streak at risk';
        lastIn.style.color = '#dc2626';
    } else {
        lastIn.textContent = c.last_check_in ? 'Last: ' + c.last_check_in : 'Not started';
    }

    streakRow.appendChild(current);
    streakRow.appendChild(best);
    streakRow.appendChild(lastIn);
    info.appendChild(title);
    info.appendChild(streakRow);

    var btn = document.createElement('button');
    if (alreadyDone) {
        btn.textContent = '✓ Done today';
        btn.className   = 'btn-done';
        btn.disabled    = true;
    } else {
        btn.textContent = 'Check In';
        btn.className   = 'btn-primary';
        btn.onclick     = function () { handleCheckIn(c.id, btn); };
    }

    card.appendChild(info);
    card.appendChild(btn);

    // Edit — the thing a Side Quest has never had.
    //
    // Side Quests are the only content a person types into this app, and they
    // were write-once: no rename, no removal, and no DELETE route to build one
    // on. So a typo was permanent, and a habit you stopped doing sat in the
    // list forever with "Not started" beside it — a daily reminder of a thing
    // you gave up, inside an app whose first design rule is never to punish
    // somebody for showing up.
    //
    // No confirm() anywhere: a browser modal blocks the page, and this is a
    // habit tracker, not a bank. Removal takes a second deliberate tap on a
    // button that has changed its own label to say exactly what it will do.
    var editBtn = document.createElement('button');
    editBtn.type = 'button';
    editBtn.className = 'challenge-edit-btn';
    editBtn.textContent = 'Edit';
    editBtn.setAttribute('aria-label', 'Edit ' + c.title);
    editBtn.addEventListener('click', function () {
        if (card.querySelector('.challenge-editor')) return;
        editBtn.hidden = true;
        card.appendChild(_buildChallengeEditor(c, card, editBtn));
    });
    card.appendChild(editBtn);
    return card;
}

function _buildChallengeEditor(c, card, editBtn) {
    var box = document.createElement('div');
    box.className = 'challenge-editor';

    var field = document.createElement('input');
    field.type = 'text';
    field.className = 'challenge-edit-input';
    field.value = c.title;
    field.maxLength = 100;
    field.setAttribute('aria-label', 'New name for ' + c.title);

    var note = document.createElement('p');
    note.className = 'challenge-edit-note';

    var save = document.createElement('button');
    save.type = 'button';
    save.className = 'btn-primary challenge-edit-save';
    save.textContent = 'Save';
    save.addEventListener('click', async function () {
        var title = field.value.trim();
        if (!title || title === c.title) { close(); return; }
        save.disabled = true;
        var r = await api('/api/challenges/' + c.id, 'PATCH', { title: title });
        save.disabled = false;
        if (r && r.status === 200) { await loadChallenges(); return; }
        note.textContent = (r && r.data && r.data.error) || 'Could not rename that.';
    });

    // Two taps. Acorns get the same treatment for the same reason: an action
    // nothing can undo should not be one tap away from an exploratory finger.
    var pending = false;
    var remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'challenge-edit-remove';
    remove.textContent = 'Remove';
    remove.addEventListener('click', async function () {
        if (!pending) {
            pending = true;
            remove.textContent = 'Tap again to remove';
            remove.classList.add('is-confirming');
            note.textContent = 'Your mission streak, XP and levels are not affected.';
            return;
        }
        remove.disabled = true;
        var r = await api('/api/challenges/' + c.id, 'DELETE');
        if (r && r.status === 200) { await loadChallenges(); return; }
        remove.disabled = false;
        note.textContent = 'Could not remove that — try again in a moment.';
    });

    var cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'challenge-edit-cancel';
    cancel.textContent = 'Cancel';
    cancel.addEventListener('click', close);

    function close() {
        box.remove();
        editBtn.hidden = false;
    }

    var row = document.createElement('div');
    row.className = 'challenge-edit-row';
    row.appendChild(save);
    row.appendChild(cancel);
    row.appendChild(remove);

    box.appendChild(field);
    box.appendChild(row);
    box.appendChild(note);
    return box;
}

async function handleCreateChallenge(event) {
    event.preventDefault();
    setError('create-error', '');

    // NOT 'tchallenge-title': that prefix belongs to the TEAM challenge cards.
    // This is the Side Quests form input, id="challenge-title" in index.html.
    // A blanket rename caught it and broke side-quest creation silently — the
    // handler is async, so the TypeError became an unhandled rejection rather
    // than a visible error.
    var titleInput = document.getElementById('challenge-title');
    var title = titleInput.value.trim();
    if (!title) return;

    var result = await api('/api/challenges', 'POST', { title: title });
    if (!result) return;

    if (result.status === 201) {
        titleInput.value = '';
        await loadChallenges();
    } else {
        setError('create-error', result.data.error || 'Could not create challenge.');
    }
}

async function handleCheckIn(id, btn) {
    btn.disabled    = true;
    btn.textContent = '...';

    var result = await api('/api/challenges/' + id + '/checkin', 'POST');
    if (!result) return;

    if (result.status === 200) {
        await loadChallenges();
    } else {
        btn.disabled    = false;
        btn.textContent = 'Check In';
    }
}

// ── Age question (Route A proposal, 2026-11-16) ─────────────────────────────
// Neutral by design: month and year, no default, every year listed, no hint
// of an age limit, the same wording at sign-up and for existing accounts.
// The server decides everything; nothing here is a control. Copy approved
// by the owner on 2026-11-17 (STREAKFIT_CHILD_SAFETY_DECISIONS.md, decision 8).
// The locked sheet shows the server's own wording (account_locked_message,
// which carries the retention window); `locked` is only its fallback.
var AGE_COPY = {
    question: 'When were you born?',
    title: 'One quick question',
    why: 'We ask everyone this once. Only an age range is kept, not your birthday.',
    month: 'Month',
    year: 'Year',
    chooseBoth: 'Please choose the month and year you were born.',
    continueBtn: 'Continue',
    notNow: 'Not now',
    answerNow: 'Answer the birthday question',
    featureUnavailable: "This part of StreakFit isn't available on your account.",
    // Route B (packet sections 13-14): an under-13 answer is offered Kids
    // mode, never a dead end. DRAFT copy for Tim's review (section 14); the
    // server's wording (kids_mode_offer) is shown when it answers.
    kidsOfferTitle: 'Try Kids mode',
    kidsOffer: 'StreakFit accounts are for people aged 13 and over. Kids mode is for everyone younger: the same daily moves, with no account. Your progress stays on this device.',
    kidsOfferStart: 'Start Kids mode',
    kidsOfferLogin: 'Already have an account? Log in above.',
    lockedTitle: "This account can't be used",
    locked: "StreakFit accounts are for people aged 13 and over, so this account can't be used and will be deleted after 30 days. You can download your data or delete the account now. Kids mode on this device is available instead: it needs no account.",
    useKids: 'Use Kids mode',
    download: 'Download my data',
    deleteAcct: 'Delete my account',
    logout: 'Log out'
};
var KIDS_MODE_URL = '/kids';
var AGE_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
    'August', 'September', 'October', 'November', 'December'];

function _fillBirthSelects(monthId, yearId) {
    var m = document.getElementById(monthId);
    var y = document.getElementById(yearId);
    if (!m || !y || m.options.length) return;
    function add(sel, value, label) {
        var o = document.createElement('option');
        o.value = value;
        o.textContent = label;
        sel.appendChild(o);
    }
    add(m, '', AGE_COPY.month);
    AGE_MONTHS.forEach(function (name, i) { add(m, String(i + 1), name); });
    add(y, '', AGE_COPY.year);
    var now = new Date().getFullYear();
    for (var yr = now; yr >= now - 120; yr--) add(y, String(yr), String(yr));
    m.value = '';
    y.value = '';
}

function _readBirthSelects(monthId, yearId) {
    var m = document.getElementById(monthId);
    var y = document.getElementById(yearId);
    if (!m || !y || !m.value || !y.value) return null;
    return { month: parseInt(m.value, 10), year: parseInt(y.value, 10) };
}

// This device answered the age question as under 13 (or opened Kids mode).
// The soft anti-retry flag of the FTC COPPA FAQ: sign-up here shows the Kids
// mode offer instead of the form. Log in stays available, for a grown-up
// with an account on a shared device.
function _ageGated() {
    try { return localStorage.getItem('sf_age_gate') === '1'; } catch (e) { return false; }
}

// Under-13s are not blocked (FTC COPPA FAQ D.4/D.6): where sign-up was, an
// offer of Kids mode, which needs no account and sends nothing about them.
function _showKidsModeOffer(message) {
    var form = document.getElementById('register-form');
    if (form) form.hidden = true;
    var offer = document.getElementById('kids-offer');
    if (offer) {
        var text = document.getElementById('kids-offer-text');
        if (text) text.textContent = message || AGE_COPY.kidsOffer;
        offer.hidden = false;
    }
}

function _hideKidsModeOffer() {
    var offer = document.getElementById('kids-offer');
    if (offer) offer.hidden = true;
}

// The same rule as the server's _age_band_from_birth: during the birth month
// the birthday is assumed not to have happened yet (the safe direction).
// Review B-1 (2026-11-17): the server counts in UTC and this device in its
// own time zone, so near a month boundary they can disagree. Under 13 by
// EITHER date counts as under 13 here, so this page is never less careful
// than the server and an under-13 answer never sends the typed name and
// password.
function _ageOn(year, month, birth) {
    return year - birth.year - (month <= birth.month ? 1 : 0);
}
function _isUnder13(birth) {
    var now = new Date();
    var local = _ageOn(now.getFullYear(), now.getMonth() + 1, birth);
    var utc = _ageOn(now.getUTCFullYear(), now.getUTCMonth() + 1, birth);
    return local < 13 || utc < 13;
}

// Re-review R-6: wherever this device is flagged, a fresh Kids mode epoch is
// written with it (see KIDS_EPOCH_KEY), so no grown-up's older tab mark can
// count. If the epoch can't be saved, the stored account token is dropped
// instead: fail closed.
function _flagDeviceUnder13() {
    try { localStorage.setItem('sf_age_gate', '1'); } catch (e) {}
    _newKidsEpoch();
}

function _enterKidsModeOffer(message) {
    _flagDeviceUnder13();
    var form = document.getElementById('register-form');
    if (form) form.reset();
    _showKidsModeOffer(message);
}

function openKidsMode() {
    _flagDeviceUnder13();
    window.location.assign(KIDS_MODE_URL);
}

function _ageSheet(overlayClass) {
    var overlay = document.createElement('div');
    overlay.className = 'age-overlay ' + overlayClass;
    var sheet = document.createElement('div');
    sheet.className = 'danger-sheet age-sheet';
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-modal', 'true');
    overlay.appendChild(sheet);
    return { overlay: overlay, sheet: sheet };
}

function _ageText(sheet, tag, cls, text) {
    var el = document.createElement(tag);
    el.className = cls;
    el.textContent = text;
    sheet.appendChild(el);
    return el;
}

function openAgeQuestion() {
    if (document.querySelector('.age-overlay')) return;
    var parts = _ageSheet('age-question-overlay');
    var sheet = parts.sheet;
    _ageText(sheet, 'h2', 'danger-title', AGE_COPY.title);
    _ageText(sheet, 'p', 'danger-body', AGE_COPY.question);

    var row = document.createElement('div');
    row.className = 'age-question-row';
    ['age-birth-month', 'age-birth-year'].forEach(function (id, i) {
        var sel = document.createElement('select');
        sel.id = id;
        sel.className = 'age-select';
        sel.setAttribute('aria-label', i === 0 ? 'Birth month' : 'Birth year');
        row.appendChild(sel);
    });
    sheet.appendChild(row);
    _ageText(sheet, 'p', 'danger-note', AGE_COPY.why);
    var err = _ageText(sheet, 'p', 'danger-error', '');
    err.setAttribute('role', 'alert');

    var actions = document.createElement('div');
    actions.className = 'danger-actions';
    var later = document.createElement('button');
    later.type = 'button';
    later.className = 'btn-secondary age-later';
    later.textContent = AGE_COPY.notNow;
    later.addEventListener('click', function () { parts.overlay.remove(); });
    var go = document.createElement('button');
    go.type = 'button';
    go.className = 'btn-primary';
    go.textContent = AGE_COPY.continueBtn;
    go.addEventListener('click', async function () {
        err.textContent = '';
        var birth = _readBirthSelects('age-birth-month', 'age-birth-year');
        if (!birth) { err.textContent = AGE_COPY.chooseBoth; return; }
        go.disabled = true;
        var result = await api('/api/me/age', 'POST',
            { birth_month: birth.month, birth_year: birth.year });
        go.disabled = false;
        if (result && (result.status === 200 || result.status === 409)) {
            parts.overlay.remove();
            await loadDashboard();
            return;
        }
        err.textContent = (result && result.data && result.data.message) || AGE_COPY.chooseBoth;
    });
    actions.appendChild(later);
    actions.appendChild(go);
    sheet.appendChild(actions);
    document.body.appendChild(parts.overlay);
    _fillBirthSelects('age-birth-month', 'age-birth-year');
}

function openLockedAccount(message) {
    var existing = document.querySelector('.age-overlay');
    if (existing && existing.classList.contains('age-locked-overlay')) return;
    if (existing) existing.remove();
    var parts = _ageSheet('age-locked-overlay');
    var sheet = parts.sheet;
    _ageText(sheet, 'h2', 'danger-title', AGE_COPY.lockedTitle);
    _ageText(sheet, 'p', 'danger-body', message || AGE_COPY.locked);
    var actions = document.createElement('div');
    actions.className = 'age-locked-actions';
    // Review K-1: the notice's Kids mode is real. Leaving for it signs this
    // device out of the locked account; nothing of the account goes along.
    function useKids() {
        parts.overlay.remove();
        _resetAccountState();
        localStorage.removeItem('streakfit_token');
        openKidsMode();
    }
    [[AGE_COPY.useKids, useKids, 'btn-primary age-use-kids'],
     [AGE_COPY.download, handleExportData, 'btn-secondary'],
     [AGE_COPY.deleteAcct, openDeleteAccount, 'danger-confirm'],
     // Flagged like "Use Kids mode": logging out must not lead back to a
     // sign-up form that takes a different birthday.
     [AGE_COPY.logout, function () { parts.overlay.remove(); _flagDeviceUnder13(); handleLogout(); }, 'btn-secondary']
    ].forEach(function (spec) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = spec[2];
        b.textContent = spec[0];
        b.addEventListener('click', spec[1]);
        actions.appendChild(b);
    });
    sheet.appendChild(actions);
    document.body.appendChild(parts.overlay);
}

// ── Init ──────────────────────────────────────────────────────────────────────

// ── A grown-up's account on a device flagged under 13 (review B-2) ───────────
// A device that answered under 13 (sf_age_gate) may also be a family device a
// grown-up signs in on. On such a device the app never opens an account just
// because a token is stored: the grown-up types their password again in this
// tab first. So "Leave Kids mode" (or Back/Forward, or a reload after a child
// has used the tab) lands on Log In, never on someone's dashboard. Kids mode
// clears the per-tab confirmation when it opens.
//
// OWNER SWITCH (Tim): set to false to restore the previous behaviour, where a
// stored token opens the dashboard on any device.
var GATED_DEVICE_ASKS_FOR_PASSWORD = true;
var ADULT_HERE_KEY = 'sf_adult_here';       // sessionStorage: this tab only
// Re-review R-1: sessionStorage is copied into tabs opened from a tab
// (window.open, Duplicate tab) and restored with closed tabs and sessions,
// so a mark alone could outlive a child's use of Kids mode. Every opening of
// Kids mode writes a fresh random value here (static/kids.js), and a tab's
// mark counts only while it holds the CURRENT value: any use of Kids mode
// cancels every copied, duplicated or restored mark at once. Device only;
// never sent anywhere.
var KIDS_EPOCH_KEY = 'sf_gate_epoch';      // localStorage: this device
var LOGIN_NOTE_KEY = 'sf_login_note';      // localStorage: R-4, this device

// The current epoch, or null when it is missing or unreadable. Re-review
// R-6: a missing epoch never matches anything (fail closed); it used to read
// as '0', which an old mark made before any epoch existed would match.
function _kidsEpoch() {
    try { return localStorage.getItem(KIDS_EPOCH_KEY) || null; } catch (e) { return null; }
}
// Write a fresh random epoch; true when it was saved. On failure the stored
// token is dropped, so nothing can be opened from it without a password.
function _newKidsEpoch() {
    try {
        var rnd = new Uint32Array(2);
        crypto.getRandomValues(rnd);
        var value = rnd[0].toString(36) + rnd[1].toString(36);
        localStorage.setItem(KIDS_EPOCH_KEY, value);
        if (localStorage.getItem(KIDS_EPOCH_KEY) === value) return true;
    } catch (e) {}
    try { localStorage.removeItem('streakfit_token'); } catch (e) {}
    return false;
}
function _adultConfirmedHere() {
    var epoch = _kidsEpoch();
    if (!epoch) return false;
    try { return sessionStorage.getItem(ADULT_HERE_KEY) === 'e:' + epoch; } catch (e) { return false; }
}
function _markAdultHere(on) {
    try {
        if (on) {
            // A flagged device with no epoch yet (flagged before epochs
            // existed, or the value was cleared) gets one now, so this
            // log in counts; if it can't be saved the mark never counts.
            if (!_kidsEpoch() && _ageGated()) _newKidsEpoch();
            sessionStorage.setItem(ADULT_HERE_KEY, 'e:' + _kidsEpoch());
            localStorage.removeItem(LOGIN_NOTE_KEY);
        } else {
            sessionStorage.removeItem(ADULT_HERE_KEY);
        }
    } catch (e) {}
}

// True when a stored account must not be opened without a fresh password.
function _accountNeedsPasswordHere() {
    return GATED_DEVICE_ASKS_FOR_PASSWORD && _ageGated() && !_adultConfirmedHere();
}

// Sign this tab out of the stored account and show Log In with a short note.
// Nothing is sent: the token is simply dropped, as Log out does.
function _askGrownUpToLogIn() {
    _resetAccountState();
    localStorage.removeItem('streakfit_token');
    // R-4: this device keeps opening on Log In with the note (reload, Back,
    // Forward, other tabs) rather than on the Kids mode offer, until a
    // grown-up logs in again. The offer stays one tap away (Register).
    try { localStorage.setItem(LOGIN_NOTE_KEY, '1'); } catch (e) {}
    _showLogInWithNote();
}

function _showLogInWithNote() {
    clearErrors();
    showTab('login');
    var note = document.getElementById('login-gated-note');
    if (note) note.hidden = false;
    showView('auth');
}

function _loginNoteHere() {
    try { return localStorage.getItem(LOGIN_NOTE_KEY) === '1'; } catch (e) { return false; }
}

// Re-review R-2: a dashboard left open in another tab must not stay on show
// once this device's account is no longer confirmed for it -- Kids mode was
// opened somewhere (the epoch changed) or the token was dropped by another
// tab. It switches to Log In with the note; nothing is sent.
function _dashboardShowing() {
    var dash = document.getElementById('dashboard-view');
    return !!(dash && !dash.hidden) && !isGuest;
}
function _dropStaleAccountView() {
    if (!GATED_DEVICE_ASKS_FOR_PASSWORD || !_ageGated() || !_dashboardShowing()) return false;
    if (localStorage.getItem('streakfit_token') && _adultConfirmedHere()) return false;
    _askGrownUpToLogIn();
    return true;
}
window.addEventListener('storage', function (e) {
    if (e.key === null || e.key === 'streakfit_token' || e.key === KIDS_EPOCH_KEY
            || e.key === 'sf_age_gate') {
        _dropStaleAccountView();
    }
});

// Back/Forward can restore an earlier page from the browser's cache without
// running init again; the same rule applies to it.
window.addEventListener('pageshow', function (e) {
    if (!e.persisted || !_accountNeedsPasswordHere()) return;
    var dash = document.getElementById('dashboard-view');
    if (localStorage.getItem('streakfit_token') || (dash && !dash.hidden)) _askGrownUpToLogIn();
});

async function init() {
    _fillBirthSelects('reg-birth-month', 'reg-birth-year');
    if (_ageGated()) _showKidsModeOffer();

    var joinParam = new URLSearchParams(window.location.search).get('join');
    if (joinParam) {
        _pendingJoinCode = joinParam.trim().toUpperCase();
        window.history.replaceState(null, '', window.location.pathname);
    }

    if (localStorage.getItem('streakfit_token') && _accountNeedsPasswordHere()) {
        _askGrownUpToLogIn();
    } else if (!localStorage.getItem('streakfit_token') && _ageGated() && _loginNoteHere()) {
        _showLogInWithNote();      // R-4
    } else if (localStorage.getItem('streakfit_token')) {
        await loadDashboard();
        if (localStorage.getItem('streakfit_token')) {
            showView('dashboard');
        }
    } else {
        showView('auth');
    }
}

document.addEventListener('DOMContentLoaded', init);

// ── Exercise Coach Modal ──────────────────────────────────────────────────────

var _exModalOverlay = null;

function openExerciseModal(ex) {
    if (!_exModalOverlay) {
        _exModalOverlay = document.createElement('div');
        _exModalOverlay.className = 'ex-modal-overlay';
        _exModalOverlay.setAttribute('role', 'dialog');
        _exModalOverlay.setAttribute('aria-modal', 'true');
        _exModalOverlay.addEventListener('click', function (e) {
            if (e.target === _exModalOverlay) closeExerciseModal();
        });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && _exModalOverlay.classList.contains('open')) {
                closeExerciseModal();
            }
        });
        document.body.appendChild(_exModalOverlay);
    }

    // Rebuild content each open
    _exModalOverlay.innerHTML = '';
    _exModalOverlay.setAttribute('aria-labelledby', 'ex-modal-name');

    var modal = document.createElement('div');
    modal.className = 'ex-modal';

    var closeBtn = document.createElement('button');
    closeBtn.className = 'ex-modal-close';
    closeBtn.setAttribute('aria-label', 'Close');
    closeBtn.textContent = '✕';
    closeBtn.addEventListener('click', closeExerciseModal);

    if (ex.image_url) {
        var imgEl = document.createElement('img');
        imgEl.className = 'ex-modal-img';
        imgEl.src = ex.image_url;
        imgEl.alt = ex.name;
        imgEl.onerror = function () { this.style.display = 'none'; };
        modal.appendChild(imgEl);
    }

    var nameEl = document.createElement('h2');
    nameEl.className = 'ex-modal-name';
    nameEl.id = 'ex-modal-name';
    nameEl.textContent = ex.name;

    modal.appendChild(closeBtn);
    modal.appendChild(nameEl);

    var data = COACH_DATA[ex.key];
    if (data) {
        var whatSection = document.createElement('div');
        whatSection.className = 'ex-modal-section';

        var whatTitle = document.createElement('h3');
        whatTitle.className = 'ex-modal-section-title';
        whatTitle.textContent = 'What this is';

        var whatText = document.createElement('p');
        whatText.className = 'ex-modal-text';
        whatText.textContent = data.what;

        whatSection.appendChild(whatTitle);
        whatSection.appendChild(whatText);
        modal.appendChild(whatSection);

        var howSection = document.createElement('div');
        howSection.className = 'ex-modal-section';

        var howTitle = document.createElement('h3');
        howTitle.className = 'ex-modal-section-title';
        howTitle.textContent = 'How to do it';

        var howList = document.createElement('ol');
        howList.className = 'ex-modal-list';
        data.how.forEach(function (step) {
            var li = document.createElement('li');
            li.textContent = step;
            howList.appendChild(li);
        });

        howSection.appendChild(howTitle);
        howSection.appendChild(howList);
        modal.appendChild(howSection);

        var whySection = document.createElement('div');
        whySection.className = 'ex-modal-section';

        var whyTitle = document.createElement('h3');
        whyTitle.className = 'ex-modal-section-title';
        whyTitle.textContent = 'Why it matters';

        var whyText = document.createElement('p');
        whyText.className = 'ex-modal-text';
        whyText.textContent = data.why;

        whySection.appendChild(whyTitle);
        whySection.appendChild(whyText);
        modal.appendChild(whySection);

        var mistakesSection = document.createElement('div');
        mistakesSection.className = 'ex-modal-section';

        var mistakesTitle = document.createElement('h3');
        mistakesTitle.className = 'ex-modal-section-title';
        mistakesTitle.textContent = 'Common mistakes';

        var mistakesList = document.createElement('ul');
        mistakesList.className = 'ex-modal-list';
        data.mistakes.forEach(function (m) {
            var li = document.createElement('li');
            li.textContent = m;
            mistakesList.appendChild(li);
        });

        mistakesSection.appendChild(mistakesTitle);
        mistakesSection.appendChild(mistakesList);
        modal.appendChild(mistakesSection);

        var tipSection = document.createElement('div');
        tipSection.className = 'ex-modal-section';

        var tipTitle = document.createElement('h3');
        tipTitle.className = 'ex-modal-section-title';
        tipTitle.textContent = 'Beginner tip';

        var tipText = document.createElement('p');
        tipText.className = 'ex-modal-tip';
        tipText.textContent = data.tip;

        tipSection.appendChild(tipTitle);
        tipSection.appendChild(tipText);
        modal.appendChild(tipSection);
    }

    _exModalOverlay.appendChild(modal);
    _exModalOverlay.classList.add('open');
    document.body.style.overflow = 'hidden';
    closeBtn.focus();
}

function closeExerciseModal() {
    if (_exModalOverlay) {
        _exModalOverlay.classList.remove('open');
        document.body.style.overflow = '';
    }
}

// ── Coach panel ───────────────────────────────────────────────────────────────

var _coachPanel   = null;
var _coachThread  = null;
var _coachInput   = null;
var _coachSendBtn = null;
// In-session conversation memory for Rickie — only completed user+assistant
// pairs are stored, so what we send back is always strictly alternating.
var _coachHistory = [];

// ── Rickie mood (UI-only — derived from existing currentUser data, never sent to the backend) ──

var RICKIE_MOODS = {
    neutral:     { emoji: '🦝', title: 'Ready when you are' },
    'warming-up': { emoji: '🔥', title: 'Streak warming up' },
    'fired-up':   { emoji: '⚡', title: 'Streak is on fire' },
    celebrating: { emoji: '🎉', title: 'Milestone day!' }
};

function getRickieMood() {
    var streak = (currentUser && currentUser.current_streak) || 0;
    if ([7, 14, 30, 100].indexOf(streak) !== -1) return 'celebrating';
    if (streak >= 7) return 'fired-up';
    if (streak >= 1) return 'warming-up';
    return 'neutral';
}

function _updateRickieMoodBadge() {
    var badge = document.getElementById('coach-mood-badge');
    if (!badge) return;
    if (_rickieNeutral()) {
        badge.hidden = true;
        return;
    }
    badge.hidden = false;
    var mood = RICKIE_MOODS[getRickieMood()];
    badge.textContent = mood.emoji;
    badge.title = mood.title;
    badge.className = 'coach-mood-badge coach-mood-' + getRickieMood();
}

function openCoach(context) {
    // No entry point is shown under Off; this covers any that is missed, and
    // the server refuses the question anyway (409 rickie_off).
    if (_rickieOff()) return;
    if (!_askRickieAllowed()) return;   // no capability (B1)
    if (!_coachPanel) {
        _coachPanel = document.createElement('section');
        _coachPanel.className = 'card coach-panel';

        var header = document.createElement('div');
        header.className = 'coach-header';

        var headerLeft = document.createElement('div');
        headerLeft.className = 'coach-header-left';

        var avatar = document.createElement('img');
        avatar.className = 'coach-avatar';
        avatar.src = RICKIE_EXPRESSION_SVG.neutral;
        avatar.alt = 'Rickie';

        var title = document.createElement('p');
        title.className = 'coach-title';
        title.textContent = 'Rickie';

        var moodBadge = document.createElement('span');
        moodBadge.id = 'coach-mood-badge';
        moodBadge.className = 'coach-mood-badge';

        headerLeft.appendChild(avatar);
        headerLeft.appendChild(title);
        headerLeft.appendChild(moodBadge);

        var closeBtn = document.createElement('button');
        closeBtn.className = 'coach-close';
        closeBtn.textContent = 'Close';
        closeBtn.addEventListener('click', function () {
            _coachPanel.hidden = true;
        });

        header.appendChild(headerLeft);
        header.appendChild(closeBtn);

        _coachThread = document.createElement('div');
        _coachThread.className = 'coach-thread';

        var inputRow = document.createElement('div');
        inputRow.className = 'coach-input-row';

        _coachInput = document.createElement('input');
        _coachInput.type = 'text';
        _coachInput.className = 'coach-input';
        _coachInput.placeholder = 'Ask Rickie…';
        _coachInput.maxLength = 500;
        _coachInput.setAttribute('autocomplete', 'off');
        _coachInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') _submitCoachMessage();
        });

        _coachSendBtn = document.createElement('button');
        _coachSendBtn.className = 'btn-primary coach-send';
        _coachSendBtn.textContent = 'Ask';
        _coachSendBtn.addEventListener('click', _submitCoachMessage);

        inputRow.appendChild(_coachInput);
        inputRow.appendChild(_coachSendBtn);

        // Disclosure, always visible under the box (Tim, 2026-12-18).
        var aiNotice = document.createElement('p');
        aiNotice.id = 'coach-ai-notice';
        aiNotice.className = 'coach-ai-notice';
        aiNotice.textContent = 'Your messages to Rickie are sent to Anthropic\u2019s AI to answer.';

        _coachPanel.appendChild(header);
        _coachPanel.appendChild(_coachThread);
        _coachPanel.appendChild(inputRow);
        _coachPanel.appendChild(aiNotice);

        // Any use of the panel keeps the break-reminder session going (R4-S2).
        ['keydown', 'pointerdown'].forEach(function (ev) {
            _coachPanel.addEventListener(ev, function () { _coachSessionTouch(true); _coachSessionTick(); });
        });
        _coachThread.addEventListener('scroll', function () { _coachSessionTouch(true); }, { passive: true });

        // Appended to the page itself rather than inserted before Side
        // Quests. The old mount point was an unguarded
        // `querySelector('.side-quests-section').parentNode`, which happened
        // to keep working when Side Quests moved to the Progress pane — the
        // panel was its sibling, not its child. That is luck, not design, and
        // it stops being lucky the moment anyone wraps the panes in container
        // elements. Anchoring to the page is the thing that was actually meant.
        // No pane class on purpose: Rickie is opened from Today and from the
        // insight card, and belongs in both. (A third entry point, the Team
        // Rickie card, was removed with that card — his personal coaching is
        // deliberately unaffected, which is why this anchor stays page-level.)
        var host = document.querySelector('main.container');
        if (!host) return;
        host.appendChild(_coachPanel);
    }

    _coachPanel.hidden = false;
    _coachSessionTouch(false);       // opening starts (or continues) a session
    _startCoachSessionClock();
    _updateRickieMoodBadge();
    _applyRickieExpression();
    _coachPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });

    if (context && context.type === 'insight') {
        _sendCoachMessage('Tell me more about today’s insight', context);
    } else {
        _showCoachOpener();
        _coachInput.focus();
    }
    _maybeCoachLateNightNudge();
}

// ── Break reminder (teens by default; owner decision 2026-12-18, NS1) ─────────
//
// A gentle nudge in Rickie's voice at the top of the panel. It never blocks:
// the box stays usable, and "Thanks, Rickie" dismisses it. /api/me ->
// coach_break carries the settings, and is null for anyone who gets no
// reminder (adults, by default). Two triggers:
//
//   * long session (tester round 4, R4-S2): time with the panel IN USE, not
//     the gaps between messages (a teen has 3 questions a day, so message
//     gaps almost never added up). A session starts when the panel opens;
//     any use of it (typing, sending, a tap, a scroll) keeps it alive, and
//     idle_minutes (10) with no use ends it -- panel closed, tab hidden, or
//     left open untouched. Once a session that has seen real use is
//     `minutes` (20) old, the page asks the server.
//   * late night: the DEVICE's clock (the server knows no timezone), checked
//     when the panel opens and after each reply.
//
// Either way the server decides (POST /api/coach/break-nudge): at most once
// per cooldown (an hour) per ACCOUNT, whichever device asks (nit 2).
var COACH_BREAK_LINES = {
    long_session: 'Hey, we\u2019ve been chatting a while! My tail says it\u2019s break time: '
        + 'stretch, grab some water, or go do something fun. I\u2019ll be right here later.',
    late_night: 'It\u2019s pretty late! Rest is part of training too. How about we pick this up '
        + 'tomorrow? I\u2019ll keep your spot warm.'
};
// The session: {start, lastUse, used, nextAskAt}; null between sessions.
var _coachSession = null;
var _coachSessionTimer = null;
var _coachBreakAsking = false;
var _coachLateAskedAt = 0;

function _coachBreakPolicy() {
    return (!isGuest && currentUser && currentUser.coach_break) || null;
}

function _coachBreakMs(policy, key, fallback) {
    var v = policy && policy[key];
    return (typeof v === 'number' ? v : fallback) * 60000;
}

// Start a session, or carry on the current one if it has not gone idle.
function _coachSessionTouch(realUse, now) {
    var policy = _coachBreakPolicy();
    if (!policy) return;
    now = now || Date.now();
    var idle = _coachBreakMs(policy, 'idle_minutes', 10);
    if (!_coachSession || now - _coachSession.lastUse > idle) {
        _coachSession = { start: now, lastUse: now, used: false,
                          nextAskAt: now + _coachBreakMs(policy, 'minutes', 20) };
    }
    _coachSession.lastUse = now;
    if (realUse) _coachSession.used = true;
}

function _coachPanelInUse() {
    return !!(_coachPanel && !_coachPanel.hidden && document.visibilityState !== 'hidden');
}

// Is a long-session ask due now? Pure on its inputs, so it is easy to read.
function _coachLongSessionDue(policy, session, now) {
    if (!policy || !policy.minutes || !session || !session.used) return false;
    if (now - session.lastUse > _coachBreakMs(policy, 'idle_minutes', 10)) return false;
    return now >= session.nextAskAt;
}

function _coachSessionTick() {
    var policy = _coachBreakPolicy();
    var now = Date.now();
    if (!policy || !_coachPanelInUse()) return;
    if (!_coachLongSessionDue(policy, _coachSession, now)) return;
    // Whatever the server answers, the next ask is another `minutes` away.
    _coachSession.nextAskAt = now + _coachBreakMs(policy, 'minutes', 20);
    _askCoachBreakNudge('long_session');
}

function _startCoachSessionClock() {
    if (_coachSessionTimer || !_coachBreakPolicy()) return;
    _coachSessionTimer = setInterval(function () {
        if (!_coachPanel || _coachPanel.hidden) {
            clearInterval(_coachSessionTimer);
            _coachSessionTimer = null;
            return;
        }
        _coachSessionTick();
    }, 30000);
}

async function _askCoachBreakNudge(kind) {
    if (_coachBreakAsking || !_coachBreakPolicy() || !_coachPanel) return;
    if (_coachPanel.querySelector('.coach-break-nudge')) return;   // one at a time
    _coachBreakAsking = true;
    try {
        var r = await api('/api/coach/break-nudge', 'POST', { kind: kind });
        if (r && r.status === 200 && r.data && r.data.show) _showCoachBreakNudge(kind);
    } finally {
        _coachBreakAsking = false;
    }
}

function _coachIsLateNight(policy, now) {
    var w = policy && policy.late_night;
    if (!w) return false;
    var h = (now || new Date()).getHours();
    return w.start > w.end ? (h >= w.start || h < w.end) : (h >= w.start && h < w.end);
}

function _maybeCoachLateNightNudge() {
    var policy = _coachBreakPolicy();
    if (!policy || !_coachIsLateNight(policy)) return;
    // Ask the server at most once per cooldown from this page; it keeps the
    // real limit, per account.
    var now = Date.now();
    if (_coachLateAskedAt && now - _coachLateAskedAt < _coachBreakMs(policy, 'cooldown_minutes', 60)) return;
    _coachLateAskedAt = now;
    _askCoachBreakNudge('late_night');
}

// Shown only after the server said yes (_askCoachBreakNudge).
function _showCoachBreakNudge(kind) {
    var policy = _coachBreakPolicy();
    if (!policy || !_coachPanel || !COACH_BREAK_LINES[kind]) return;
    if (_coachPanel.querySelector('.coach-break-nudge')) return;   // one at a time

    var box = document.createElement('div');
    box.className = 'coach-break-nudge';
    box.setAttribute('role', 'status');          // read out politely, never steals focus
    box.setAttribute('aria-live', 'polite');
    box.dataset.kind = kind;

    var text = document.createElement('p');
    text.className = 'coach-break-text';
    var sr = document.createElement('span');
    sr.className = 'visually-hidden';
    sr.textContent = 'Break reminder from Rickie: ';
    text.appendChild(sr);
    text.appendChild(document.createTextNode(COACH_BREAK_LINES[kind]));

    var dismiss = document.createElement('button');
    dismiss.type = 'button';
    dismiss.className = 'coach-break-dismiss';
    dismiss.textContent = 'Thanks, Rickie';
    // The accessible name starts with the visible words, so "click Thanks,
    // Rickie" works for voice control (tester round 4, nit 1; WCAG 2.5.3).
    dismiss.setAttribute('aria-label', 'Thanks, Rickie: dismiss the break reminder');
    dismiss.addEventListener('click', function () {
        box.remove();
        if (_coachInput && !_coachInput.disabled) _coachInput.focus();
    });

    box.appendChild(text);
    box.appendChild(dismiss);
    var header = _coachPanel.querySelector('.coach-header');
    if (header && header.nextSibling) _coachPanel.insertBefore(box, header.nextSibling);
    else _coachPanel.appendChild(box);
}

// ── Report a Rickie reply (owner decision 2026-12-18, NS1) ────────────────────
//
// A small Report control under each stored reply. Opens a short form: a
// reason (the server's COACH_REPORT_CATEGORIES, same order) and an optional
// note. The server copies the reply and the few turns before it from its own
// records; the page sends only the reply's id. Calm receipt, no drama.
var COACH_REPORT_REASONS = [
    ['harmful', 'Harmful'],
    ['unsafe_advice', 'Wrong or unsafe advice'],
    ['inappropriate_content', 'Inappropriate'],
    ['other', 'Something else']
];
var _coachReportSeq = 0;

// `question` is what the person asked. Used only for a FIXED reply (its id
// starts "fixed-"; tester round 4, nit 3): nothing about those is stored, so
// the form offers to send the question with the report: ticked, said
// plainly, and easy to untick.
function _addCoachReportControl(msgEl, replyId, question) {
    var row = document.createElement('div');
    row.className = 'coach-report-row';
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'coach-report-btn';
    btn.textContent = 'Report';
    btn.setAttribute('aria-label', 'Report this reply from Rickie');
    btn.setAttribute('aria-expanded', 'false');
    btn.addEventListener('click', function () { _toggleCoachReportForm(row, btn, replyId, question); });
    row.appendChild(btn);
    msgEl.appendChild(row);
}

function _toggleCoachReportForm(row, btn, replyId, question) {
    var open = row.querySelector('.coach-report-form');
    if (open) {
        open.remove();
        btn.setAttribute('aria-expanded', 'false');
        btn.focus();
        return;
    }
    var n = ++_coachReportSeq;
    var form = document.createElement('form');
    form.className = 'coach-report-form';
    form.noValidate = true;

    var fs = document.createElement('fieldset');
    var legend = document.createElement('legend');
    legend.textContent = 'What\u2019s wrong with this reply?';
    fs.appendChild(legend);
    COACH_REPORT_REASONS.forEach(function (pair, i) {
        var id = 'coach-report-' + n + '-' + pair[0];
        var label = document.createElement('label');
        label.className = 'coach-report-reason';
        label.htmlFor = id;
        var input = document.createElement('input');
        input.type = 'radio';
        input.name = 'coach-report-reason-' + n;
        input.value = pair[0];
        input.id = id;
        if (i === 0) input.required = true;
        label.appendChild(input);
        label.appendChild(document.createTextNode(' ' + pair[1]));
        fs.appendChild(label);
    });
    form.appendChild(fs);

    var noteId = 'coach-report-note-' + n;
    var noteLabel = document.createElement('label');
    noteLabel.className = 'coach-report-note-label';
    noteLabel.htmlFor = noteId;
    noteLabel.textContent = 'Anything else? (optional)';
    var note = document.createElement('textarea');
    note.id = noteId;
    note.className = 'coach-report-note';
    note.rows = 2;
    note.maxLength = 500;
    form.appendChild(noteLabel);
    form.appendChild(note);

    var include = null;
    var isFixed = String(replyId).indexOf('fixed-') === 0;
    if (isFixed && question) {
        var incId = 'coach-report-question-' + n;
        var incLabel = document.createElement('label');
        incLabel.className = 'coach-report-include';
        incLabel.htmlFor = incId;
        include = document.createElement('input');
        include.type = 'checkbox';
        include.id = incId;
        include.checked = true;
        incLabel.appendChild(include);
        incLabel.appendChild(document.createTextNode(' Include my question with the report'));
        form.appendChild(incLabel);
    }

    var status = document.createElement('p');
    status.className = 'coach-report-status';
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');

    var actions = document.createElement('div');
    actions.className = 'coach-report-actions';
    var send = document.createElement('button');
    send.type = 'submit';
    send.className = 'btn-primary coach-report-send';
    send.textContent = 'Send report';
    var cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'coach-report-cancel';
    cancel.textContent = 'Cancel';
    cancel.addEventListener('click', function () { _toggleCoachReportForm(row, btn, replyId, question); });
    actions.appendChild(send);
    actions.appendChild(cancel);
    form.appendChild(actions);
    form.appendChild(status);

    form.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') { e.preventDefault(); _toggleCoachReportForm(row, btn, replyId, question); }
    });
    form.addEventListener('submit', async function (e) {
        e.preventDefault();
        var picked = form.querySelector('input[type=radio]:checked');
        if (!picked) {
            status.textContent = 'Pick a reason first.';
            var first = form.querySelector('input[type=radio]');
            if (first) first.focus();
            return;
        }
        send.disabled = true;
        cancel.disabled = true;
        status.textContent = 'Sending\u2026';
        var body = {
            subject_type: 'coach_reply',
            subject_ref: String(replyId),
            category: picked.value,
            note: note.value.trim()
        };
        if (include && include.checked) body.question = question;
        var res = await api('/api/reports', 'POST', body);
        if (res && (res.status === 201 || res.status === 200)) {
            form.remove();
            btn.textContent = 'Reported';
            btn.disabled = true;
            btn.setAttribute('aria-expanded', 'false');
            var done = document.createElement('p');
            done.className = 'coach-report-done';
            done.setAttribute('role', 'status');
            done.setAttribute('aria-live', 'polite');
            done.textContent = 'Thanks for telling us. We\u2019ll take a look at that reply.';
            row.appendChild(done);
            return;
        }
        send.disabled = false;
        cancel.disabled = false;
        if (res && res.status === 429) {
            status.textContent = 'That\u2019s a lot of reports in a short time. Please try again later.';
        } else if (res && res.status === 404) {
            status.textContent = 'That reply isn\u2019t saved any more, so it can\u2019t be reported.';
        } else {
            status.textContent = 'That did not send. Try again in a moment.';
        }
    });

    row.appendChild(form);
    btn.setAttribute('aria-expanded', 'true');
    var firstRadio = form.querySelector('input[type=radio]');
    if (firstRadio) firstRadio.focus();
}

// The blank page, and why it was worth fixing.
//
// "Ask Rickie" opened an empty thread with an "Ask Rickie…" placeholder and
// nothing else — no greeting, no statement of what he is for, no sign that
// he knows anything about you. A reviewer sat in front of it and could not
// think of a question. That is the ordinary blank-page problem, except here
// a wrong guess costs a real API call and gets a deflection back, which
// teaches somebody that he is not much use before he has had a chance to be.
//
// So: one line from him, and three things to tap. Entirely local — nothing
// here calls /api/coach until the person chooses to, so the opener is free
// and the starters are not guesses at what he can answer, they are the
// things his prompt is actually built to handle.
//
// Deliberately NOT here: anything that implies he was waiting, remembering,
// or pleased to see you again. See the character rules — he is a companion,
// not something you owe attention to.
var _coachOpenerShown = false;

// "How do I do a Squat properly?" read "do a Arm Circles" for a plural or a
// vowel (tester round 1, N2). A plural move name takes no article; a single
// one takes "an" before a vowel sound.
function _howDoIDo(name) {
    var plural = /s$/i.test(name) && !/ss$/i.test(name);
    var article = plural ? '' : (/^[aeiou]/i.test(name) ? 'an ' : 'a ');
    return 'How do I do ' + article + name + ' properly?';
}

function _coachStarters() {
    var starters = [
        'Help me stay motivated today',
        'How do streaks work here?',
        'What are acorns for?'
    ];
    // If they have a mission in front of them, the most useful question is
    // about the thing they are about to do.
    var next = document.querySelector('.daily-exercise-row.is-next .daily-exercise-name');
    if (next && next.textContent.trim()) {
        starters[0] = _howDoIDo(next.textContent.trim());
    }
    return starters;
}

function _showCoachOpener() {
    if (_coachOpenerShown || !_coachThread || _coachThread.children.length) return;
    _coachOpenerShown = true;

    _appendCoachMsg('coach',
        'Ask me about your moves, your streak, or how StreakFit works. '
        + 'If I do not know something, I will say so.');

    var row = document.createElement('div');
    row.className = 'coach-starters';
    _coachStarters().forEach(function (q) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'coach-starter';
        b.textContent = q;
        b.addEventListener('click', function () {
            row.remove();
            _sendCoachMessage(q, { type: 'general' });
        });
        row.appendChild(b);
    });
    _coachThread.appendChild(row);
}

function _submitCoachMessage() {
    var msg = _coachInput.value.trim();
    if (!msg) return;
    _coachInput.value = '';
    _sendCoachMessage(msg, { type: 'general' });
}

// Shown when the failure did not come from our server, so carries no line of
// its own: no connection, or a 502 from the host while the app restarts.
var COACH_CRISIS_FALLBACK = 'If you\u2019re thinking about hurting yourself, call or text 988 (Suicide & Crisis Lifeline, US) any time, or your local emergency number if you\u2019re in danger, and tell a trusted adult.';

async function _sendCoachMessage(message, context) {
    if (_coachInput.disabled) return;      // one question at a time
    var thread = _coachThread;
    _coachInput.disabled   = true;
    _coachSendBtn.disabled = true;

    var isAutoTrigger = (context && context.type === 'insight');
    if (!isAutoTrigger) {
        _appendCoachMsg('user', message);
    }

    var loadingEl = _appendCoachMsg('coach', '…');

    // Send the recent conversation so Rickie can follow up and stay consistent.
    var historyToSend = _coachHistory.slice(-8);
    var result = await api('/api/coach', 'POST', { message: message, context: context, history: historyToSend });

    if (!result) {
        // The login ended while Rickie was being asked, and api() put Log In on
        // the page. Only generic guidance belongs on that screen, and nothing
        // once another account has signed in.
        if (!localStorage.getItem('streakfit_token')) {
            var loginError = document.getElementById('login-error');
            var said = loginError.textContent;      // "Session expired...", or nothing after Log out
            showTab('login');
            setError('login-error', (said ? said + ' ' : '') + COACH_CRISIS_FALLBACK);
            loginError.scrollIntoView({ block: 'nearest' });
        }
        return;
    }
    if (_coachThread !== thread) return;   // signed out while the answer was read
    loadingEl.remove();
    _coachInput.disabled   = false;
    _coachSendBtn.disabled = false;

    // Every refusal shows the 988 line: a refused message may be a crisis the
    // keyword pre-check missed. The server's own wording when it sent one.
    var crisisLine = (result.data && typeof result.data.crisis_line === 'string'
        && result.data.crisis_line) || COACH_CRISIS_FALLBACK;
    if (result.status === 0 || (result.status === 200 &&
            (!result.data || typeof result.data.reply !== 'string' || !result.data.reply.trim()))) {
        _appendCoachMsg('coach', '🦝 Rickie stepped away from his burrow for a bit — try again in a little while.');
    } else if (result.status === 409 && result.data && result.data.error === 'rickie_off') {
        // Turned off on another device while this panel was open.
        _appendCoachMsg('coach', 'Rickie is turned off for this account. You can turn him back on in Settings.');
    } else if (result.status === 403 && result.data && result.data.message) {
        _appendCoachMsg('coach', result.data.message);
    } else if (result.status === 429) {
        // Only a daily cap means tomorrow; the per-minute throttle (N3) is
        // over in a minute. The server names the window that was hit.
        var win = result.data && result.data.window;
        _appendCoachMsg('coach', (result.data && result.data.shared)
            ? 'Rickie can’t take more questions right now — please try again later, or tomorrow.'
            : (win === 'day' || !win)
            ? 'You’ve reached today’s question limit — come back tomorrow.'
            : 'That’s a lot of questions at once. Give it a minute, then try again.');
    } else if (result.status !== 200) {
        _appendCoachMsg('coach', '🦝 Rickie stepped away from his burrow for a bit — try again in a little while.');
    } else {
        crisisLine = '';
        var replyEl = _appendCoachMsg('coach', result.data.reply);
        // Only a stored reply has an id, and only a stored reply can be
        // reported: the report keeps a copy of it (NS1).
        if (result.data.reply_id) _addCoachReportControl(replyEl, result.data.reply_id, message);
        _coachSessionTouch(true);
        _coachSessionTick();
        _maybeCoachLateNightNudge();
        // Only successful, complete turns become memory — keeps the stored
        // history strictly alternating for coherent follow-ups.
        _coachHistory.push({ role: 'user', content: message });
        _coachHistory.push({ role: 'assistant', content: result.data.reply });
        if (_coachHistory.length > 16) _coachHistory = _coachHistory.slice(-16);
    }
    if (crisisLine) _appendCoachMsg('coach', crisisLine);

    _coachInput.focus();
}

function _appendCoachMsg(role, text) {
    var wrap = document.createElement('div');
    wrap.className = 'coach-msg coach-msg-' + role;

    var lines = text.split('\n').filter(function (line) { return line.trim() !== ''; });
    if (lines.length === 0) lines = [text];

    lines.forEach(function (line) {
        var p = document.createElement('p');
        p.className = 'coach-msg-line';
        p.textContent = line; // textContent — never innerHTML
        wrap.appendChild(p);
    });

    _coachThread.appendChild(wrap);
    _coachThread.scrollTop = _coachThread.scrollHeight;
    return wrap;
}
