from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any


HIGH_FINGER_LOAD_TYPES = {"limit", "home_strength", "projecting"}
MIN_HIGH_LOAD_GAP_DAYS = 2


@dataclass
class GuardrailResult:
    allowed: bool
    warnings: list[str] = field(default_factory=list)
    recommended_swap: str | None = None


def check_recovery_guardrails(
    proposed_date: date,
    proposed_type: str,
    recent_logs: list[dict[str, Any]],
    planned_sessions: list[dict[str, Any]],
) -> GuardrailResult:
    """Deterministic tendon & fatigue check before scheduling or starting a session."""
    warnings: list[str] = []
    recommended_swap: str | None = None
    is_high_load = proposed_type in HIGH_FINGER_LOAD_TYPES

    if recent_logs:
        latest = recent_logs[0]
        finger_health = latest.get("finger_health")
        if finger_health is not None and finger_health <= 2 and is_high_load:
            warnings.append(
                f"Last logged finger health was {finger_health}/5 on {latest['session_date']}. "
                "High finger load is blocked to protect pulleys."
            )
            recommended_swap = "volume_tech"

    if is_high_load:
        existing_high_dates: list[date] = []
        for item in list(recent_logs) + list(planned_sessions):
            if item.get("session_type") in HIGH_FINGER_LOAD_TYPES:
                d = date.fromisoformat(item["session_date"])
                if d != proposed_date:
                    existing_high_dates.append(d)

        for d in existing_high_dates:
            gap = abs((proposed_date - d).days)
            if gap < MIN_HIGH_LOAD_GAP_DAYS:
                warnings.append(
                    f"Conflicts with high-load session on {d.isoformat()} "
                    f"({gap} day gap; minimum is {MIN_HIGH_LOAD_GAP_DAYS} days)."
                )
                recommended_swap = "volume_tech"

    return GuardrailResult(
        allowed=len(warnings) == 0,
        warnings=warnings,
        recommended_swap=recommended_swap,
    )


def build_weekly_schedule(
    week_start: date,
    floating_gym_date: date,
    is_deload: bool = False,
) -> list[dict[str, Any]]:
    """
    Generates the 4-session week around fixed Thu (Limit) + Fri (Volume/Tech)
    plus the user's floating gym day and 1 home hangboard/pull-up day.
    `week_start` must be a Monday.
    """
    if week_start.weekday() != 0:
        raise ValueError("week_start must be a Monday.")

    thursday = week_start + timedelta(days=3)
    friday = week_start + timedelta(days=4)

    if floating_gym_date in (thursday, friday):
        raise ValueError("Floating gym day cannot be Thursday or Friday.")

    near_thu_fri = abs((floating_gym_date - thursday).days) <= 1 or abs((floating_gym_date - friday).days) <= 1
    if is_deload:
        thu_type, fri_type, float_type = "deload", "deload", "deload"
    else:
        thu_type = "limit"
        fri_type = "volume_tech"
        float_type = "volume_tech" if near_thu_fri else "projecting"

    sessions = [
        {
            "week_start": week_start.isoformat(),
            "session_date": thursday.isoformat(),
            "location": "gym",
            "session_type": thu_type,
            "focus_notes": "Max strength / limit bouldering (3-5 min rests)." if not is_deload else "Deload: 70% intensity, clean movement.",
        },
        {
            "week_start": week_start.isoformat(),
            "session_date": friday.isoformat(),
            "location": "gym",
            "session_type": fri_type,
            "focus_notes": "Sub-maximal volume, silent feet, technique, core." if not is_deload else "Deload: light technique & mobility.",
        },
        {
            "week_start": week_start.isoformat(),
            "session_date": floating_gym_date.isoformat(),
            "location": "gym",
            "session_type": float_type,
            "focus_notes": (
                "Moderate volume / power endurance (close to Thu/Fri)."
                if float_type == "volume_tech"
                else "Full-problem projecting or board session."
            ),
        },
    ]

    if not is_deload:
        preferred_home_offsets = [0, 1, 6, 2]
        for offset in preferred_home_offsets:
            candidate = week_start + timedelta(days=offset)
            if candidate == floating_gym_date:
                continue
            check = check_recovery_guardrails(candidate, "home_strength", [], sessions)
            if check.allowed:
                sessions.append(
                    {
                        "week_start": week_start.isoformat(),
                        "session_date": candidate.isoformat(),
                        "location": "home",
                        "session_type": "home_strength",
                        "focus_notes": "Max hangs (20mm, 4-5x7-10s) + weighted/hard pull-ups + antagonists.",
                    }
                )
                break

    sessions.sort(key=lambda s: s["session_date"])
    return sessions
