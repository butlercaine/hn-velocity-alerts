"""Pydantic data models for HN Alerts."""

from datetime import datetime
from pydantic import BaseModel, computed_field


class Story(BaseModel):
    """Represents a tracked HackerNews story with velocity metrics."""
    
    story_id: int
    title: str
    url: str | None = None
    hn_url: str = ""
    score: int
    comments: int
    created_at: datetime
    snapshot_time: datetime
    score_velocity: float = 0.0
    comment_velocity: float = 0.0
    smoothed_score_velocity: float = 0.0
    smoothed_comment_velocity: float = 0.0
    peak_score_velocity: float = 0.0
    peak_comment_velocity: float = 0.0
    velocity_history: list[dict] = []
    alerted_score: bool = False
    alerted_comment: bool = False
    is_outlier: bool = False
    
    def __init__(self, **data):
        # Auto-compute hn_url if not provided
        if "hn_url" not in data or not data["hn_url"]:
            if "story_id" in data:
                data["hn_url"] = f"https://news.ycombinator.com/item?id={data['story_id']}"
        super().__init__(**data)


class Snapshot(BaseModel):
    """A point-in-time snapshot of a story's metrics."""
    
    story_id: int
    score: int
    comments: int
    snapshot_time: datetime


class Alert(BaseModel):
    """An alert triggered when a story exceeds velocity thresholds."""
    
    story_id: int
    title: str
    url: str | None
    hn_url: str
    score: int
    comments: int
    score_velocity: float
    comment_velocity: float
    benchmark_at_trigger: float
    trigger_type: str  # "score" or "comment"
    triggered_at: datetime


class Benchmark(BaseModel):
    """Rolling benchmark metrics for velocity comparison."""
    
    score_benchmark: float = 0.0
    comment_benchmark: float = 0.0
    last_updated: datetime
    stories_in_window: int = 0
