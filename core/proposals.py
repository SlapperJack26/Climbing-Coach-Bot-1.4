from __future__ import annotations

import json
from typing import Any

from core.db import Database


class ProposalEngine:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create_proposal(
        self,
        source: str,
        diff_payload: dict[str, Any],
        rationale: str,
        linked_video_id: int | None = None,
    ) -> int:
        """Creates a pending plan update proposal without mutating the live plan."""
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO plan_proposals (status, source, linked_video_id, diff_payload_json, rationale)
                VALUES ('pending', ?, ?, ?, ?)
                """,
                (source, linked_video_id, json.dumps(diff_payload), rationale),
            )
            return int(cur.lastrowid)

    def get_proposal(self, proposal_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM plan_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["diff_payload"] = json.loads(data.pop("diff_payload_json"))
        return data

    def resolve_proposal(
        self,
        proposal_id: int,
        decision: str,
        user_feedback: str = "",
    ) -> dict[str, Any]:
        if decision not in ("approved", "rejected"):
            raise ValueError("Decision must be 'approved' or 'rejected'.")

        proposal = self.get_proposal(proposal_id)
        if not proposal:
            raise ValueError(f"Proposal {proposal_id} not found.")
        if proposal["status"] != "pending":
            raise ValueError(f"Proposal {proposal_id} is already {proposal['status']}.")

        with self.db.connect() as conn:
            if decision == "approved":
                self._apply_diff(conn, proposal["diff_payload"])

            conn.execute(
                """
                UPDATE plan_proposals
                SET status = ?, user_feedback = ?, resolved_at = datetime('now')
                WHERE id = ?
                """,
                (decision, user_feedback, proposal_id),
            )

        return self.get_proposal(proposal_id)  # type: ignore[return-value]

    def _apply_diff(self, conn: Any, diff: dict[str, Any]) -> None:
        action = diff.get("action")

        if action == "replace_week_schedule":
            week_start = diff["week_start"]
            conn.execute(
                "DELETE FROM weekly_schedule WHERE week_start = ? AND status = 'planned'",
                (week_start,),
            )
            for s in diff["sessions"]:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO weekly_schedule
                        (block_id, week_start, session_date, location, session_type, focus_notes, status)
                    VALUES (?, ?, ?, ?, ?, ?, 'planned')
                    """,
                    (
                        s.get("block_id"),
                        s["week_start"],
                        s["session_date"],
                        s["location"],
                        s["session_type"],
                        s.get("focus_notes", ""),
                    ),
                )

        elif action == "update_session_focus":
            conn.execute(
                """
                UPDATE weekly_schedule
                SET session_type = ?, focus_notes = ?
                WHERE session_date = ? AND location = ?
                """,
                (
                    diff["session_type"],
                    diff["focus_notes"],
                    diff["session_date"],
                    diff["location"],
                ),
            )
        else:
            raise ValueError(f"Unsupported diff action: {action}")
