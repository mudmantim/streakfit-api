#!/usr/bin/env python3
"""Teams subsystem — create, join, and the member roster the team panel
reads (Operation: No Dead Ends, R2.8)."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from verification._client import run_module_standalone
from verification._fixtures import SMOKE_PASSWORD, build_team_scenario, fetch_user_id


def run(api, results, scenario):
    users = scenario.users
    team_id = scenario.team_id

    status, detail = api.request("GET", f"/api/teams/{team_id}", token=users["a"]["token"])
    ok = results.check(
        "teams.detail_readable_by_creator",
        status == 200 and detail.get("member_count") == 2,
        f"status={status} member_count={detail.get('member_count')}",
    )
    if ok:
        # The roster is keyed by user_id now, and only security.py resolved
        # ids before — and it runs after this module. Resolved here so teams
        # does not depend on another module having run first.
        for role in ("a", "b"):
            if users[role].get("id") is None:
                fetch_user_id(api, results, users, role,
                              check_name=f"teams.fetch_{role}_user_id")

        # Identify members by user_id, not by login.
        #
        # The roster stopped returning other people's login identifiers — it
        # sends `name`, a chosen display name or a stable "Member N". These
        # smoke accounts are called qa_smoke_* and carry a run tag, which is
        # exactly the machine-looking shape `_safe_display_name` refuses, so
        # matching on the login here would never succeed again.
        roster_ids = {m["user_id"] for m in detail["members"]}
        results.check(
            "teams.roster_lists_both_members",
            {users["a"]["id"], users["b"]["id"]} <= roster_ids,
            f"roster={roster_ids}",
        )
        # The guarantee itself, on a live server: no member-visible response
        # may contain another account's login.
        #
        # The first version of this check was VACUOUS and an adversarial
        # review said so. Smoke accounts are called `qa_smoke_*`, and a `qa_`
        # prefix was already refused by the old name resolver, so "the login
        # is absent" could never fail here no matter how broken the roster
        # was. It passed against an implementation that published ordinary
        # logins verbatim.
        #
        # So it asserts the POSITIVE shape as well: peers get a chosen display
        # name or "Member N", and nothing else. These accounts never set a
        # display name, so every label must be a Member ordinal — which fails
        # immediately if anything falls back to a username, whatever that
        # username happens to look like.
        body = json.dumps(detail)
        results.check(
            "teams.roster_carries_no_login_identifier",
            all(users[r]["username"] not in body for r in ("a", "b")),
            f"detail={body[:200]}",
        )
        names = [m.get("name") for m in detail["members"]]
        results.check(
            "teams.roster_labels_are_never_derived_from_a_login",
            all(re.fullmatch(r"Member \d+", n or "") for n in names),
            f"names={names} (these accounts set no display name, so every "
            f"label must be a Member ordinal)",
        )
        # Nobody passes for Rickie or a teammate (security check 2026-12-27).
        # The name is cleared again: later checks expect accounts without one.
        def rename(role, name):
            return api.request("PATCH", "/api/me", token=users[role]["token"],
                               body={"display_name": name})[0]

        posed = {n: rename("a", n) for n in ("Rickie", "R1ckie", "StreakFit Support", "Member 2")}
        results.check("teams.nobody_passes_for_rickie_or_staff",
                      all(code == 400 for code in posed.values()), f"statuses={posed}")
        first, copied = rename("b", "Smoke Pal"), rename("a", "sm0ke pal")
        cleared = rename("b", None)
        results.check("teams.teammate_name_cannot_be_copied",
                      (first, copied, cleared) == (200, 400, 200),
                      f"first={first} copied={copied} cleared={cleared}")
        results.check(
            "teams.creator_flag_correct",
            any(m["user_id"] == users["a"]["id"] and m["is_creator"] for m in detail["members"]),
        )
        results.check(
            "teams.non_creator_flag_correct",
            any(m["user_id"] == users["b"]["id"] and not m["is_creator"] for m in detail["members"]),
        )

        # Witness fields: the roster's whole purpose is showing whether the
        # people you share a campfire with moved today. Shipped without them
        # for the life of the team feature.
        member = next((m for m in detail["members"] if m["user_id"] == users["a"]["id"]), {})
        results.check(
            "teams.roster_carries_today_status",
            "completed_today" in member and "completed_today_count" in member,
            f"member keys={sorted(member)}",
        )
        results.check(
            "teams.roster_carries_streak",
            isinstance(member.get("current_streak"), int),
            f"current_streak={member.get('current_streak')!r}",
        )
        # No leaderboard: the roster must not arrive pre-sorted by who is ahead.
        results.check(
            "teams.roster_not_ranked_by_streak",
            [m["is_creator"] for m in detail["members"]][0] is True,
            "creator should lead the roster, not the highest streak",
        )

        campfire = detail.get("campfire", {})
        results.check(
            "teams.campfire_reports_next_stage",
            campfire.get("next_stage") == "Small Flame" and campfire.get("next_stage_at") == 100,
            f"campfire={campfire}",
        )

    # Listed in A's teams list (not just the detail route).
    status, teams_list = api.request("GET", "/api/teams", token=users["a"]["token"])
    ok = results.check("teams.list_readable", status == 200, f"status={status}")
    if ok:
        results.check("teams.appears_in_creator_list", any(t["id"] == team_id for t in teams_list))
        row = next((t for t in teams_list if t["id"] == team_id), {})
        results.check(
            "teams.list_carries_moved_today",
            isinstance(row.get("moved_today"), int),
            f"moved_today={row.get('moved_today')!r}",
        )

    # Joining with a garbage code fails cleanly.
    status, _ = api.request(
        "POST", f"/api/teams/{team_id}/join", token=users["c"]["token"], body={"code": "WRONG1"}
    )
    results.check("teams.bad_code_rejected", status == 403, f"status={status}")

    # Already-joined member can't join twice.
    status, _ = api.request(
        "POST", f"/api/teams/{team_id}/join",
        token=users["b"]["token"], body={"code": scenario.invite_code},
    )
    results.check("teams.duplicate_join_rejected", status == 400, f"status={status}")

    _check_teen_team_is_for_teens(api, results, scenario)

    return scenario


def _check_teen_team_is_for_teens(api, results, scenario):
    """Owner decision NS3 (2026-12-18): a teen's team admits only teens. A
    throwaway qa_smoke_ teen account creates a Smoke Test team and the adult
    smoke account A tries its code. Both are removed by cleanup_qa_smoke."""
    import datetime
    username = f"qa_smoke_teen_{scenario.run_tag}"
    teen_birth = {"birth_month": 1, "birth_year": datetime.date.today().year - 15}
    status, _ = api.request("POST", "/api/register",
                            body={"username": username, "password": SMOKE_PASSWORD, **teen_birth})
    if not results.check("teams.teen_register", status == 201, f"status={status}"):
        return
    status, data = api.request("POST", "/api/login",
                               body={"username": username, "password": SMOKE_PASSWORD})
    if not results.check("teams.teen_login", status == 200 and "access_token" in data,
                         f"status={status}"):
        return
    status, created = api.request("POST", "/api/teams", token=data["access_token"],
                                  body={"name": f"Smoke Test {scenario.run_tag} teen"})
    if not results.check("teams.teen_creates_team", status == 201 and "team" in created,
                         f"status={status}"):
        return
    team = created["team"]
    status, body = api.request("POST", f"/api/teams/{team['id']}/join",
                               token=scenario.users["a"]["token"],
                               body={"code": team["invite_code"]})
    results.check(
        "teams.adult_refused_from_teen_team",
        status == 403 and body.get("teen_team_only") is True
        and body.get("error", "").startswith("This team is for teens."),
        f"status={status} body={body} (a 200 means the server is not enforcing "
        f"the age policy: STREAKFIT_AGE_POLICY=off turns this rule off too)",
    )
    # Tester round 4, nit 5: looking the code up shows the adult only the
    # refusal, never the team's name or member count.
    status, body = api.request("GET", f"/api/teams/lookup/{team['invite_code']}",
                               token=scenario.users["a"]["token"])
    results.check(
        "teams.adult_lookup_of_teen_team_shows_only_refusal",
        status == 403 and body.get("teen_team_only") is True
        and "name" not in body and "member_count" not in body,
        f"status={status} body_keys={sorted((body or {}).keys())}",
    )


if __name__ == "__main__":
    run_module_standalone("Teams subsystem verification", build_team_scenario, run)
