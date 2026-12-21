from __future__ import annotations

import os

import discord
from discord.ext import commands
from dotenv import load_dotenv

from agent.coach import ClimbingCoachAgent
from bot.views import ProposalActionButton
from core.db import Database
from core.proposals import ProposalEngine


class ClimbingCoachBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)

        self.db = Database(os.getenv("DB_PATH", "coach.db"))
        self.proposals = ProposalEngine(self.db)
        self.agent = ClimbingCoachAgent(db=self.db, proposals=self.proposals)

        self.coach_chat_channel_id = int(os.getenv("COACH_CHAT_CHANNEL_ID", "0"))
        self.video_review_channel_id = int(os.getenv("VIDEO_REVIEW_CHANNEL_ID", "0"))
        self.plan_updates_channel_id = int(os.getenv("PLAN_UPDATES_CHANNEL_ID", "0"))

    async def setup_hook(self) -> None:
        self.add_dynamic_items(ProposalActionButton)
        await self.load_extension("bot.cogs.coaching")
        await self.load_extension("bot.cogs.video")
        await self.tree.sync()

    async def on_ready(self) -> None:
        print(f"Logged in as {self.user} (ID: {self.user.id})")


def main() -> None:
    load_dotenv()
    token = os.environ["DISCORD_TOKEN"]
    bot = ClimbingCoachBot()
    bot.run(token)


if __name__ == "__main__":
    main()
