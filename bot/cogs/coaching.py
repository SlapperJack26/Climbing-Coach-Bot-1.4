from __future__ import annotations

import asyncio
from datetime import date, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from bot.views import build_proposal_embed, build_proposal_view
from core.rules import build_weekly_schedule


def _monday_of_week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _chunk_text(text: str, limit: int = 1950) -> list[str]:
    return [text[i : i + limit] for i in range(0, len(text), limit)] or ["(Empty response)"]


class CoachingCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def publish_proposal(self, proposal_id: int, fallback_channel: discord.abc.Messageable) -> None:
        proposal = self.bot.proposals.get_proposal(proposal_id)  # type: ignore[attr-defined]
        if not proposal:
            return

        target_channel = self.bot.get_channel(self.bot.plan_updates_channel_id) or fallback_channel  # type: ignore[attr-defined]
        embed = build_proposal_embed(proposal)
        view = build_proposal_view(proposal_id)
        await target_channel.send(embed=embed, view=view)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        if message.channel.id != self.bot.coach_chat_channel_id:  # type: ignore[attr-defined]
            return

        async with message.channel.typing():
            reply = await asyncio.to_thread(self.bot.agent.send_message, message.content)  # type: ignore[attr-defined]

        for chunk in _chunk_text(reply.text):
            await message.reply(chunk, mention_author=False)

        for prop_id in reply.created_proposal_ids:
            await self.publish_proposal(prop_id, fallback_channel=message.channel)

    @app_commands.command(name="float", description="Set your floating gym day (YYYY-MM-DD) and propose the week's schedule.")
    @app_commands.describe(
        floating_date="Date for your floating gym session in YYYY-MM-DD format",
        is_deload="Set True if this is a Week 4 deload week",
    )
    async def float_day(
        self,
        interaction: discord.Interaction,
        floating_date: str,
        is_deload: bool = False,
    ) -> None:
        try:
            target = date.fromisoformat(floating_date)
            week_start = _monday_of_week(target)
            sessions = build_weekly_schedule(week_start, target, is_deload=is_deload)
        except ValueError as exc:
            await interaction.response.send_message(f"Invalid date: {exc}", ephemeral=True)
            return

        prop_id = self.bot.proposals.create_proposal(  # type: ignore[attr-defined]
            source="schedule_shift",
            diff_payload={
                "action": "replace_week_schedule",
                "week_start": week_start.isoformat(),
                "sessions": sessions,
            },
            rationale=f"Floating gym day set to {target.isoformat()} (deload={is_deload}).",
        )

        await interaction.response.send_message(
            f"Created **Proposal #{prop_id}** for week of `{week_start.isoformat()}`. Review and approve it in <#{self.bot.plan_updates_channel_id}>.",  # type: ignore[attr-defined]
            ephemeral=True,
        )
        await self.publish_proposal(prop_id, fallback_channel=interaction.channel)

    @app_commands.command(name="plan", description="Show your active climbing & home training schedule for this week.")
    async def show_plan(self, interaction: discord.Interaction) -> None:
        week_start = _monday_of_week(date.today()).isoformat()
        sessions = self.bot.db.get_week_schedule(week_start)  # type: ignore[attr-defined]

        if not sessions:
            await interaction.response.send_message(
                f"No approved schedule yet for the week of `{week_start}`. Use `/float YYYY-MM-DD` to generate one."
            )
            return

        embed = discord.Embed(
            title=f"Active Training Plan — Week of {week_start}",
            color=discord.Color.blue(),
        )
        for s in sessions:
            status_icon = {"planned": "🗓️", "completed": "✅", "skipped": "⏭️"}.get(s["status"], "•")
            embed.add_field(
                name=f"{status_icon} {s['session_date']} ({s['location'].title()}) — {s['session_type']}",
                value=s["focus_notes"] or "No notes",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="status", description="View recent finger health, RPE logs, and pending plan proposals.")
    async def show_status(self, interaction: discord.Interaction) -> None:
        recent_logs = self.bot.db.get_recent_logs(limit=5)  # type: ignore[attr-defined]
        with self.bot.db.connect() as conn:  # type: ignore[attr-defined]
            pending_count = conn.execute(
                "SELECT COUNT(*) FROM plan_proposals WHERE status = 'pending'"
            ).fetchone()[0]

        embed = discord.Embed(title="Training Status & Recovery", color=discord.Color.teal())
        embed.add_field(name="Pending Proposals", value=str(pending_count), inline=True)

        if recent_logs:
            lines = [
                f"• **{l['session_date']}** `{l['session_type']}` — RPE: {l['rpe']}/10 | Fingers: {l['finger_health']}/5 | Skin: {l['skin_status']}/5"
                for l in recent_logs
            ]
            embed.add_field(name="Last 5 Sessions", value="\n".join(lines), inline=False)
        else:
            embed.add_field(name="Last 5 Sessions", value="No workouts logged yet.", inline=False)

        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CoachingCog(bot))
