from datetime import date

from core.db import Database
from core.proposals import ProposalEngine
from core.rules import build_weekly_schedule, check_recovery_guardrails


def test_weekly_schedule_places_home_session_with_48h_buffer():
    week_start = date(2026, 12, 21)
    floating = date(2026, 12, 23)
    sessions = build_weekly_schedule(week_start, floating)

    by_loc = {s["location"]: s for s in sessions}
    assert "home" in by_loc
    assert by_loc["home"]["session_date"] == "2026-12-21"
    wed = next(s for s in sessions if s["session_date"] == "2026-12-23")
    assert wed["session_type"] == "volume_tech"


def test_guardrail_blocks_low_finger_health():
    recent_logs = [{"session_date": "2026-12-20", "session_type": "limit", "finger_health": 2}]
    result = check_recovery_guardrails(date(2026, 12, 23), "home_strength", recent_logs, [])
    assert not result.allowed
    assert result.recommended_swap == "volume_tech"


def test_hitl_proposal_does_not_mutate_until_approved(tmp_path):
    db = Database(tmp_path / "test.db")
    engine = ProposalEngine(db)

    week_start = date(2026, 12, 21)
    sessions = build_weekly_schedule(week_start, date(2026, 12, 27))

    prop_id = engine.create_proposal(
        source="schedule_shift",
        diff_payload={
            "action": "replace_week_schedule",
            "week_start": week_start.isoformat(),
            "sessions": sessions,
        },
        rationale="Floating gym day set to Sunday Dec 27.",
    )

    assert db.get_week_schedule(week_start.isoformat()) == []

    resolved = engine.resolve_proposal(prop_id, "approved")
    assert resolved["status"] == "approved"
    assert len(db.get_week_schedule(week_start.isoformat())) == 4
