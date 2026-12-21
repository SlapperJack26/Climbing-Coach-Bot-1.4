from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from core.db import Database
from core.proposals import ProposalEngine
from core.rules import build_weekly_schedule, check_recovery_guardrails


def _monday_of_week(d: date) -> date:
    return d - timedelta(days=d.weekday())


class CoachTools:
    """Binds DB and ProposalEngine into clean tool functions for Gemini."""

    def __init__(self, db: Database, proposals: ProposalEngine) -> None:
        self.db = db
        self.proposals = proposals
        self.created_proposal_ids: list[int] = []

    def reset_turn_state(self) -> None:
        self.created_proposal_ids = []

    def get_training_context(self, reference_date: str = "") -> dict[str, Any]:
        """
        Fetches recent workout logs and the current week's planned schedule.
        Args:
            reference_date: Optional ISO date (YYYY-MM-DD). Defaults to today.
        """
        ref = date.fromisoformat(reference_date) if reference_date else date.today()
        week_start = _monday_of_week(ref).isoformat()
        return {
            "today": ref.isoformat(),
            "week_start": week_start,
            "current_week_schedule": self.db.get_week_schedule(week_start),
            "recent_logs": self.db.get_recent_logs(limit=7),
        }

    def check_session_safety(
        self,
        proposed_date: str,
        proposed_type: str,
    ) -> dict[str, Any]:
        """
        Runs deterministic tendon and 48-hour recovery guardrails before a workout.
        Args:
            proposed_date: ISO date (YYYY-MM-DD) for the planned session.
            proposed_type: One of limit, volume_tech, projecting, power_endurance, home_strength, deload.
        """
        target = date.fromisoformat(proposed_date)
        week_start = _monday_of_week(target).isoformat()
        recent_logs = self.db.get_recent_logs(limit=7)
        planned = self.db.get_week_schedule(week_start)

        result = check_recovery_guardrails(target, proposed_type, recent_logs, planned)
        return {
            "allowed": result.allowed,
            "warnings": result.warnings,
            "recommended_swap": result.recommended_swap,
        }

    def log_workout(
        self,
        session_date: str,
        location: str,
        session_type: str,
        rpe: int,
        finger_health: int,
        skin_status: int,
        notes: str = "",
        exercises: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Logs a completed climbing or home training session to the database.
        Args:
            session_date: ISO date (YYYY-MM-DD).
            location: Either 'gym' or 'home'.
            session_type: limit, volume_tech, projecting, power_endurance, home_strength, or deload.
            rpe: Session exertion from 1 (easy) to 10 (max effort).
            finger_health: Finger/pulley feel from 1 (painful/tweaky) to 5 (fresh/strong).
            skin_status: Skin condition from 1 (split/raw) to 5 (fresh).
            notes: Summary of climbs sent, hangboard weights, or movement cues.
            exercises: Optional list of structured exercise dicts (e.g., hangboard sets, pull-ups).
        """
        log_id = self.db.log_session(
            session_date=session_date,
            location=location,
            session_type=session_type,
            exercises=exercises or [],
            rpe=rpe,
            finger_health=finger_health,
            skin_status=skin_status,
            notes=notes,
        )
        return {"status": "logged", "log_id": log_id}

    def propose_weekly_schedule(
        self,
        floating_gym_date: str,
        rationale: str,
        is_deload: bool = False,
    ) -> dict[str, Any]:
        """
        Generates a 4-session weekly schedule around fixed Thu/Fri gym days and a floating gym day,
        then saves it as a PENDING proposal for user approval. Does NOT overwrite the live plan.
        Args:
            floating_gym_date: ISO date (YYYY-MM-DD) for the user's floating gym day.
            rationale: Brief explanation of why this schedule was chosen.
            is_deload: Set True if this is a Week 4 deload week.
        """
        floating = date.fromisoformat(floating_gym_date)
        week_start = _monday_of_week(floating)
        sessions = build_weekly_schedule(week_start, floating, is_deload=is_deload)

        proposal_id = self.proposals.create_proposal(
            source="schedule_shift",
            diff_payload={
                "action": "replace_week_schedule",
                "week_start": week_start.isoformat(),
                "sessions": sessions,
            },
            rationale=rationale,
        )
        self.created_proposal_ids.append(proposal_id)
        return {
            "status": "pending_approval",
            "proposal_id": proposal_id,
            "proposed_sessions": sessions,
        }

    def propose_session_update(
        self,
        session_date: str,
        location: str,
        new_session_type: str,
        new_focus_notes: str,
        rationale: str,
        source: str = "coach_suggestion",
        linked_video_id: int | None = None,
    ) -> dict[str, Any]:
        """
        Proposes modifying a single planned session's type or drill focus.
        Saves as PENDING for user approval.
        Args:
            session_date: ISO date (YYYY-MM-DD) of the session to modify.
            location: 'gym' or 'home'.
            new_session_type: Updated session type (e.g., 'volume_tech', 'deload').
            new_focus_notes: Specific drills or adjustments to apply.
            rationale: Why this change helps the climber.
            source: One of 'video_feedback', 'recovery_guardrail', 'coach_suggestion'.
            linked_video_id: Optional video_analyses ID if triggered by video review.
        """
        proposal_id = self.proposals.create_proposal(
            source=source,
            diff_payload={
                "action": "update_session_focus",
                "session_date": session_date,
                "location": location,
                "session_type": new_session_type,
                "focus_notes": new_focus_notes,
            },
            rationale=rationale,
            linked_video_id=linked_video_id,
        )
        self.created_proposal_ids.append(proposal_id)
        return {
            "status": "pending_approval",
            "proposal_id": proposal_id,
            "proposed_change": {
                "session_date": session_date,
                "location": location,
                "session_type": new_session_type,
                "focus_notes": new_focus_notes,
            },
        }

    def as_tool_list(self) -> list[Any]:
        return [
            self.get_training_context,
            self.check_session_safety,
            self.log_workout,
            self.propose_weekly_schedule,
            self.propose_session_update,
        ]
