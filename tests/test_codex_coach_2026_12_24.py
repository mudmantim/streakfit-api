"""The second review of the audit branch, 2026-12-24: Rickie.

Each test names the finding it reproduces and failed before its fix, unless
its docstring says otherwise.
"""
import pytest

import app as appmod

extract = appmod._coach_note_extract


# --- COACH-01: "I love running but I can't do it anymore" --------------------

@pytest.mark.parametrize('message', [
    "I love running but I can't do it anymore",
    "I love running but I can't",
    "I love running but I can’t any more 😢",
    "I love running but can't do it anymore",
    "I love running but my knee is bad so I can't do it",
    "I love running but I can't do it because of my knee",
    "I love running but I'm not able to anymore",
    "I love running but I'm unable to do that",
    "I love running. It was my favourite, but I can't do it right now",
])
def test_coach01_a_movement_they_cannot_do_is_avoided_not_encouraged(message):
    t = extract(message)
    assert (t['activities'], t['avoid_movements']) == ([], ['running'])


@pytest.mark.parametrize('message', [
    "I like yoga but I can't do that",
    "I love swimming but I can't do it anymore",
    "I love yoga and dancing but I can't do them",
])
def test_coach01_a_like_with_no_matching_avoid_is_dropped(message):
    assert not any(extract(message).values())


@pytest.mark.parametrize('message,likes,avoids', [
    ("I love running, I can't wait for it", ['running'], []),
    ("I love running and I can't get enough of it", ['running'], []),
    ("I love running but I can't believe how slow I am", ['running'], []),
    ("I love running but I can't always do it", ['running'], []),
    ("I love running but I can't do it every day", ['running'], []),
    ("I love running but I can't do jumping", ['running'], ['jumping']),
    ("I love swimming. I love running but I can't do it anymore", ['swimming'], ['running']),
    ("I can't do jumping but I love running", ['running'], ['jumping']),
])
def test_coach01_other_uses_of_cannot_leave_the_like_alone(message, likes, avoids):
    """All but the seventh passed before the fix too: they guard it."""
    t = extract(message)
    assert (t['activities'], t['avoid_movements']) == (likes, avoids)
