from __future__ import annotations

import asyncio
import re
import tempfile
from datetime import date
from pathlib import Path

import discord
import gdown
from discord.ext import commands

from agent.video_analyzer import ClimbingVideoAnalyzer, VideoAnalysisResult


SUPPORTED_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}

YOUTUBE_URL_RE = re.compile(
    r"(https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?v=|shorts/)|youtu\.be/)[\w\-?&=%]+)"
)
GDRIVE_URL_RE = re.compile(
    r"https?://drive\.google\.com/(?:file/d/|open\?id=|uc\?id=)([\w\-]+)"
)


def _download_gdrive_file(file_id: str, dest_path: Path) -> None:
    result = gdown.download(id=file_id, output=str(dest_path), quiet=True, fuzzy=True)
    if not result or not dest_path.exists() or dest_path.stat().st_size == 0:
        raise RuntimeError(
            "Failed to download from Google Drive. Make sure link sharing is set to 'Anyone with the link'."
        )


def _format_feedback_embed(video_id: int, result: VideoAnalysisResult, user_caption: str) -> discord.Embed:
    embed = discord.Embed(
        title=f"Climbing Video Review #{video_id}",
        description=result.summary,
        color=discord.Color.purple(),
    )
    if user_caption:
        embed.add_field(name="Climb Context", value=user_caption, inline=False)

    if result.strengths:
        embed.add_field(
            name="What Worked Well",
            value="\n".join(f"• {s}" for s in result.strengths),
            inline=False,
        )

    if result.timestamped_notes:
        lines = [
            f"**`{n.timestamp}` [{n.category}]** {n.observation}\n↳ *Cue:* {n.cue}"
            for n in result.timestamped_notes
        ]
        embed.add_field(name="Timestamped Breakdown", value="\n".join(lines)[:1020], inline=False)

    if result.issue_tags:
        embed.add_field(
            name="Focus Tags",
            value=", ".join(f"`{t}`" for t in result.issue_tags),
            inline=False,
        )

    return embed


class VideoReviewCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.analyzer = ClimbingVideoAnalyzer(db=bot.db)  # type: ignore[attr-defined]

    def _find_next_planned_session(self, location: str) -> dict | None:
        today_iso = date.today().isoformat()
        with self.bot.db.connect() as conn:  # type: ignore[attr-defined]
            row = conn.execute(
                """
                SELECT * FROM weekly_schedule
                WHERE status = 'planned' AND location = ? AND session_date >= ?
                ORDER BY session_date ASC
                LIMIT 1
                """,
                (location, today_iso),
            ).fetchone()
        return dict(row) if row else None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        if message.channel.id != self.bot.video_review_channel_id:  # type: ignore[attr-defined]
            return

        video_attachment = next(
            (
                a
                for a in message.attachments
                if Path(a.filename).suffix.lower() in SUPPORTED_VIDEO_EXTS
            ),
            None,
        )
        yt_match = YOUTUBE_URL_RE.search(message.content)
        gdrive_match = GDRIVE_URL_RE.search(message.content)

        if not video_attachment and not yt_match and not gdrive_match:
            return

        if video_attachment:
            thread_title = f"Review: {video_attachment.filename[:80]}"
            notes = message.content.strip()
        elif yt_match:
            thread_title = "Review: YouTube Climb Clip"
            notes = YOUTUBE_URL_RE.sub("", message.content).strip()
        else:
            thread_title = "Review: Google Drive Climb Clip"
            notes = re.sub(r"https?://\S+", "", message.content).strip()

        thread = await message.create_thread(name=thread_title, auto_archive_duration=1440)
        await thread.send("Analyzing your climb... (checking footwork, hips, and tension)")

        try:
            if video_attachment:
                suffix = Path(video_attachment.filename).suffix.lower()
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                    tmp_path = Path(tmp.name)
                try:
                    await video_attachment.save(tmp_path)
                    video_id, result = await asyncio.to_thread(
                        self.analyzer.analyze_clip,
                        tmp_path,
                        source_label=video_attachment.url,
                        climber_notes=notes,
                    )
                finally:
                    tmp_path.unlink(missing_ok=True)

            elif yt_match:
                yt_url = yt_match.group(1)
                video_id, result = await asyncio.to_thread(
                    self.analyzer.analyze_youtube_url,
                    yt_url,
                    climber_notes=notes,
                )

            else:
                file_id = gdrive_match.group(1)  # type: ignore[union-attr]
                with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
                    tmp_path = Path(tmp.name)
                try:
                    await thread.send("Downloading clip from Google Drive...")
                    await asyncio.to_thread(_download_gdrive_file, file_id, tmp_path)
                    video_id, result = await asyncio.to_thread(
                        self.analyzer.analyze_clip,
                        tmp_path,
                        source_label=f"https://drive.google.com/file/d/{file_id}/view",
                        climber_notes=notes,
                    )
                finally:
                    tmp_path.unlink(missing_ok=True)

        except Exception as exc:
            await thread.send(f"Could not analyze video: `{exc}`")
            return

        embed = _format_feedback_embed(video_id, result, notes)
        await thread.send(embed=embed)

        drill = result.recommended_drill
        if drill.should_update_plan:
            target_session = self._find_next_planned_session(drill.target_location)
            if not target_session:
                await thread.send(
                    f"**Suggested Drill:** {drill.drill_focus}\n"
                    f"*(No upcoming `{drill.target_location}` session is scheduled yet—run `/float` first to generate this week's plan.)*"
                )
                return

            updated_notes = f"{target_session['focus_notes']} | Video #{video_id} Drill: {drill.drill_focus}".strip(" |")
            prop_id = self.bot.proposals.create_proposal(  # type: ignore[attr-defined]
                source="video_feedback",
                linked_video_id=video_id,
                diff_payload={
                    "action": "update_session_focus",
                    "session_date": target_session["session_date"],
                    "location": target_session["location"],
                    "session_type": target_session["session_type"],
                    "focus_notes": updated_notes,
                },
                rationale=drill.rationale,
            )

            coaching_cog = self.bot.get_cog("CoachingCog")
            if coaching_cog:
                await coaching_cog.publish_proposal(prop_id, fallback_channel=thread)  # type: ignore[attr-defined]

            await thread.send(
                f"I created **Proposal #{prop_id}** to add this drill to your **{target_session['session_date']}** "
                f"({target_session['location']}) session. Review and approve it in <#{self.bot.plan_updates_channel_id}>."  # type: ignore[attr-defined]
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(VideoReviewCog(bot))
