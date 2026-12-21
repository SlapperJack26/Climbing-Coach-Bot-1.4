from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

from agent.tools import CoachTools
from core.db import Database
from core.proposals import ProposalEngine


SYSTEM_PROMPT = """You are a grounded, knowledgeable personal bouldering and strength coach.

ATHLETE SETUP:
- Fixed gym days: Thursday (Limit / Max Strength) and Friday (Volume / Technique).
- Floating gym day: 1 additional day per week that changes based on work schedule.
- Home gear: Hangboard and pull-up bar (1-2x/week on non-climbing days with >= 48h finger recovery).

COACHING RULES:
1. Always call `get_training_context` before giving workout advice or adjusting the schedule so you have the latest logs and dates.
2. Always call `check_session_safety` before recommending a high-finger-load session (limit, projecting, or home_strength). Respect guardrail warnings strictly—if finger health was <= 2/5 or a high-load session occurred within 48 hours, recommend a technique/volume swap.
3. HUMAN-IN-THE-LOOP RULE: You can NEVER directly overwrite the active training plan. Any schedule shift or drill/focus change MUST be submitted via `propose_weekly_schedule` or `propose_session_update`, and you must clearly tell the user the proposal ID and ask them to approve it.
4. Keep responses concise, practical, and direct—like a coach at the gym, not a textbook.
"""


@dataclass
class CoachResponse:
    text: str
    created_proposal_ids: list[int] = field(default_factory=list)


class ClimbingCoachAgent:
    def __init__(
        self,
        db: Database,
        proposals: ProposalEngine,
        api_key: str | None = None,
        model: str = "gemini-3.5-flash-lite",
    ) -> None:
        self.db = db
        self.proposals = proposals
        self.tools = CoachTools(db, proposals)
        self.client = genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"])
        self.model = model
        self._chat = self._create_chat()

    def _create_chat(self) -> Any:
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=self.tools.as_tool_list(),
            temperature=0.4,
        )
        return self.client.chats.create(model=self.model, config=config)

    def send_message(self, user_message: str) -> CoachResponse:
        self.tools.reset_turn_state()
        stamped_message = f"[Today: {date.today().isoformat()}] {user_message}"
        response = self._chat.send_message(stamped_message)

        return CoachResponse(
            text=response.text or "(No response generated.)",
            created_proposal_ids=list(self.tools.created_proposal_ids),
        )


def _run_cli() -> None:
    load_dotenv()
    db = Database(os.getenv("DB_PATH", "coach.db"))
    proposals = ProposalEngine(db)
    agent = ClimbingCoachAgent(db=db, proposals=proposals)

    print("Climbing Coach CLI ready. Type 'exit' to quit.")
    print("Commands: 'approve <id>' or 'reject <id>' to resolve pending proposals.\n")

    while True:
        user_input = input("You: ").strip()
        if not user_input or user_input.lower() in {"exit", "quit"}:
            break

        if user_input.lower().startswith(("approve ", "reject ")):
            action, raw_id = user_input.split(maxsplit=1)
            decision = "approved" if action.lower() == "approve" else "rejected"
            try:
                resolved = proposals.resolve_proposal(int(raw_id), decision)
                print(f"[HITL] Proposal #{resolved['id']} -> {resolved['status'].upper()}\n")
            except Exception as exc:
                print(f"[HITL Error] {exc}\n")
            continue

        reply = agent.send_message(user_input)
        print(f"\nCoach: {reply.text}\n")
        if reply.created_proposal_ids:
            print(f"[Pending Proposals Created: {reply.created_proposal_ids} — type 'approve <id>' to apply]\n")


if __name__ == "__main__":
    _run_cli()
