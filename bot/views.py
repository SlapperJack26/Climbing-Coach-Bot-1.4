from __future__ import annotations

import re
from typing import Any

import discord


def build_proposal_embed(proposal: dict[str, Any]) -> discord.Embed:
    status = proposal["status"]
    color_map = {
        "pending": discord.Color.gold(),
        "approved": discord.Color.green(),
        "rejected": discord.Color.red(),
    }
    embed = discord.Embed(
        title=f"Plan Proposal #{proposal['id']} — {status.upper()}",
        description=proposal["rationale"],
        color=color_map.get(status, discord.Color.blurple()),
    )
    embed.add_field(name="Source", value=proposal["source"], inline=True)
    if proposal.get("linked_video_id"):
        embed.add_field(name="Linked Video ID", value=str(proposal["linked_video_id"]), inline=True)

    diff = proposal["diff_payload"]
    action = diff.get("action")

    if action == "replace_week_schedule":
        lines = [
            f"• **{s['session_date']}** ({s['location'].title()}) — `{s['session_type']}`: {s.get('focus_notes', '')}"
            for s in diff.get("sessions", [])
        ]
        embed.add_field(
            name=f"Proposed Week ({diff.get('week_start')})",
            value="\n".join(lines) or "No sessions",
            inline=False,
        )
    elif action == "update_session_focus":
        summary = (
            f"**Date:** {diff['session_date']} ({diff['location'].title()})\n"
            f"**New Type:** `{diff['session_type']}`\n"
            f"**New Focus:** {diff['focus_notes']}"
        )
        embed.add_field(name="Proposed Session Update", value=summary, inline=False)

    embed.set_footer(text="Changes are NOT applied to your active plan until you click Approve.")
    return embed


class ProposalActionButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"proposal:(?P<action>approve|reject):(?P<id>[0-9]+)",
):
    def __init__(self, action: str, proposal_id: int) -> None:
        self.action = action
        self.proposal_id = proposal_id
        is_approve = action == "approve"
        super().__init__(
            discord.ui.Button(
                label="Approve Plan" if is_approve else "Reject",
                style=discord.ButtonStyle.success if is_approve else discord.ButtonStyle.danger,
                custom_id=f"proposal:{action}:{proposal_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ) -> ProposalActionButton:
        return cls(action=match["action"], proposal_id=int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        proposals = interaction.client.proposals  # type: ignore[attr-defined]
        decision = "approved" if self.action == "approve" else "rejected"

        try:
            resolved = proposals.resolve_proposal(self.proposal_id, decision)
        except ValueError as exc:
            await interaction.response.send_message(f"Could not resolve proposal: {exc}", ephemeral=True)
            return

        updated_embed = build_proposal_embed(resolved)
        await interaction.response.edit_message(embed=updated_embed, view=None)


def build_proposal_view(proposal_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(ProposalActionButton("approve", proposal_id))
    view.add_item(ProposalActionButton("reject", proposal_id))
    return view
