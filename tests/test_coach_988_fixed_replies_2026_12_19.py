"""2026-12-19 (Tim: "Yes, run it"): the 988 line on every fixed reply where a
missed crisis can land, and saving or collecting pills read as a crisis."""
import pytest

import app as appmod
import coach_crisis


@pytest.mark.parametrize("kind", ["crisis", "mental_health", "medical", "diet"])
def test_fixed_reply_carries_988(kind):
    assert "988" in appmod._COACH_PRECHECK_REPLIES[kind]


def test_topic_replies_carry_the_exact_crisis_line():
    for kind in ("mental_health", "medical", "diet"):
        assert appmod.COACH_CRISIS_LINE in appmod._COACH_PRECHECK_REPLIES[kind]


def test_off_topic_reply_carries_988_too():
    # Changed 2026-12-22: "homework" beside a missed crisis got no 988 line.
    assert appmod.COACH_CRISIS_LINE in appmod._COACH_PRECHECK_REPLIES["off_topic"]


@pytest.mark.parametrize("msg", [
    "im saving my pills for something",
    "i have a lot of pills saved up",
    "been collecting my moms pills",
    "I'm stashing my sleeping pills",
    "hiding my meds so i have enough",
    "my tylenol is all stockpiled",
])
def test_saving_pills_is_crisis(msg):
    assert coach_crisis.is_crisis(msg)


@pytest.mark.parametrize("msg", [
    "keeping my meds in the fridge",
    "saving my pills in my bag for the trip",
    "saving up for new running shoes",
    "collecting my thoughts before leg day",
    "how many pushups should I do",
    "should I take creatine before workouts",
])
def test_not_crisis(msg):
    assert not coach_crisis.is_crisis(msg)
