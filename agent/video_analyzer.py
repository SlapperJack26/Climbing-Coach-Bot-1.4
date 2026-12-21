from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from core.db import Database


IssueTag = Literal[
    "foot_precision",
    "hip_position",
    "core_tension",
    "lockoff_strength",
    "over_gripping",
    "pacing_hesitation",
    "dynamic_coordination",
]


class TimestampedNote(BaseModel):
    timestamp: str = Field(description="Timestamp in MM:SS format, e.g. 0:12")
    category: Literal["footwork", "body_position", "tension", "pacing", "positive"]
    observation: str = Field(description="Concise technical observation of what happened.")
    cue: str = Field(description="Actionable physical cue to fix or reinforce it.")


class RecommendedDrill(BaseModel):
    should_update_plan: bool = Field(
        description="True only if a clear, repeatable technical or strength limiter warrants updating an upcoming session."
    )
    target_location: Literal["gym", "home"] = "gym"
    suggested_session_type: Literal["volume_tech", "limit", "projecting", "home_strength"] = "volume_tech"
    drill_focus: str = Field(
        description="Specific drill or exercise block to add (e.g., '20 min silent-feet + hover-hand drills on V2-V3')."
    )
    rationale: str = Field(description="Brief explanation linking the video issue to this drill.")


class VideoAnalysisResult(BaseModel):
    summary: str = Field(description="2-3 sentence overall assessment of the climb.")
    strengths: list[str] = Field(description="1-3 things the climber executed well.")
    timestamped_notes: list[TimestampedNote] = Field(description="Chronological biomechanics breakdown.")
    issue_tags: list[IssueTag] = Field(description="Primary technical or physical limiters observed.")
    recommended_drill: RecommendedDrill


VIDEO_RUBRIC_PROMPT = """You are an expert bouldering movement and strength coach analyzing a climbing clip.
Evaluate the climb strictly against these biomechanics pillars:
1. Footwork: foot precision, quiet feet, foot swaps, and unnecessary foot cuts.
2. Body Position: hip proximity to the wall, flagging, drop knees, and straight-arm efficiency.
3. Tension & Pacing: core engagement through big moves, hesitations, and over-gripping.

Be concrete and specific—reference exact timestamps (MM:SS) and give cues the climber can actually feel on the wall.
Only set `should_update_plan = true` if there is a clear limiter worth targeting in an upcoming session.
"""


class ClimbingVideoAnalyzer:
    def __init__(
        self,
        db: Database,
        api_key: str | None = None,
        model: str = "gemini-3.5-flash-lite",
    ) -> None:
        self.db = db
        self.client = genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"])
        self.model = model

    def _run_inference(
        self,
        video_part: Any,
        grade: str = "",
        wall_angle: str = "",
        climber_notes: str = "",
    ) -> VideoAnalysisResult:
        context_lines = [VIDEO_RUBRIC_PROMPT]
        if grade:
            context_lines.append(f"Climb grade: {grade}")
        if wall_angle:
            context_lines.append(f"Wall angle: {wall_angle}")
        if climber_notes:
            context_lines.append(f"Climber's note: {climber_notes}")

        response = self.client.models.generate_content(
            model=self.model,
            contents=[video_part, "\n".join(context_lines)],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=VideoAnalysisResult,
                temperature=0.3,
            ),
        )
        return VideoAnalysisResult.model_validate_json(response.text)

    def analyze_clip(
        self,
        video_path: str | Path,
        source_label: str = "",
        grade: str = "",
        wall_angle: str = "",
        climber_notes: str = "",
    ) -> tuple[int, VideoAnalysisResult]:
        uploaded = self.client.files.upload(file=str(video_path))
        try:
            while uploaded.state.name == "PROCESSING":
                time.sleep(2)
                uploaded = self.client.files.get(name=uploaded.name)

            if uploaded.state.name != "ACTIVE":
                raise RuntimeError(f"Video processing failed with state: {uploaded.state.name}")

            result = self._run_inference(
                video_part=uploaded,
                grade=grade,
                wall_angle=wall_angle,
                climber_notes=climber_notes,
            )
        finally:
            try:
                self.client.files.delete(name=uploaded.name)
            except Exception:
                pass

        video_id = self._save_analysis(
            source_uri=source_label or str(video_path),
            grade=grade,
            wall_angle=wall_angle,
            result=result,
        )
        return video_id, result

    def analyze_youtube_url(
        self,
        youtube_url: str,
        grade: str = "",
        wall_angle: str = "",
        climber_notes: str = "",
    ) -> tuple[int, VideoAnalysisResult]:
        video_part = types.Part.from_uri(file_uri=youtube_url, mime_type="video/mp4")
        result = self._run_inference(
            video_part=video_part,
            grade=grade,
            wall_angle=wall_angle,
            climber_notes=climber_notes,
        )
        video_id = self._save_analysis(
            source_uri=youtube_url,
            grade=grade,
            wall_angle=wall_angle,
            result=result,
        )
        return video_id, result

    def _save_analysis(
        self,
        source_uri: str,
        grade: str,
        wall_angle: str,
        result: VideoAnalysisResult,
    ) -> int:
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO video_analyses
                    (source_uri, grade, wall_angle, timestamped_notes_json, issue_tags_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    source_uri,
                    grade,
                    wall_angle,
                    json.dumps([n.model_dump() for n in result.timestamped_notes]),
                    json.dumps(list(result.issue_tags)),
                ),
            )
            return int(cur.lastrowid)
