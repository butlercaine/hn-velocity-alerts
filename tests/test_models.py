"""Tests for Pydantic data models."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from hn_alerts.models import Alert, Benchmark, Snapshot, Story


class TestStory:
    """Tests for Story model."""
    
    def test_story_creation_basic(self):
        """Test basic story creation."""
        now = datetime.now(timezone.utc)
        story = Story(
            story_id=12345,
            title="Test Story",
            url="https://example.com",
            score=100,
            comments=50,
            created_at=now,
            snapshot_time=now,
        )
        
        assert story.story_id == 12345
        assert story.title == "Test Story"
        assert story.score == 100
        assert story.comments == 50
        assert story.score_velocity == 0.0
        assert story.comment_velocity == 0.0
    
    def test_story_hn_url_auto_generated(self):
        """Test that hn_url is auto-generated if not provided."""
        story = Story(
            story_id=99999,
            title="Auto URL Story",
            score=10,
            comments=5,
            created_at=datetime.now(timezone.utc),
            snapshot_time=datetime.now(timezone.utc),
        )
        
        assert story.hn_url == "https://news.ycombinator.com/item?id=99999"
    
    def test_story_hn_url_preserved(self):
        """Test that provided hn_url is preserved."""
        custom_url = "https://news.ycombinator.com/item?id=12345"
        story = Story(
            story_id=12345,
            title="Custom URL Story",
            hn_url=custom_url,
            score=10,
            comments=5,
            created_at=datetime.now(timezone.utc),
            snapshot_time=datetime.now(timezone.utc),
        )
        
        assert story.hn_url == custom_url
    
    def test_story_defaults(self):
        """Test default values."""
        story = Story(
            story_id=1,
            title="Defaults Test",
            score=0,
            comments=0,
            created_at=datetime.now(timezone.utc),
            snapshot_time=datetime.now(timezone.utc),
        )
        
        assert story.url is None
        assert story.score_velocity == 0.0
        assert story.comment_velocity == 0.0
        assert story.smoothed_score_velocity == 0.0
        assert story.smoothed_comment_velocity == 0.0
        assert story.peak_score_velocity == 0.0
        assert story.peak_comment_velocity == 0.0
        assert story.velocity_history == []
        assert story.alerted_score is False
        assert story.alerted_comment is False
        assert story.is_outlier is False
    
    def test_story_velocity_history(self):
        """Test velocity history storage."""
        now = datetime.now(timezone.utc)
        story = Story(
            story_id=123,
            title="History Test",
            score=100,
            comments=20,
            created_at=now,
            snapshot_time=now,
            velocity_history=[
                {"score_v": 50.0, "comment_v": 10.0, "time": now.isoformat()},
                {"score_v": 75.0, "comment_v": 15.0, "time": now.isoformat()},
            ],
        )
        
        assert len(story.velocity_history) == 2
        assert story.velocity_history[0]["score_v"] == 50.0


class TestSnapshot:
    """Tests for Snapshot model."""
    
    def test_snapshot_creation(self):
        """Test snapshot creation."""
        now = datetime.now(timezone.utc)
        snapshot = Snapshot(
            story_id=12345,
            score=100,
            comments=50,
            snapshot_time=now,
        )
        
        assert snapshot.story_id == 12345
        assert snapshot.score == 100
        assert snapshot.comments == 50
        assert snapshot.snapshot_time == now


class TestAlert:
    """Tests for Alert model."""
    
    def test_alert_creation(self):
        """Test alert creation."""
        now = datetime.now(timezone.utc)
        alert = Alert(
            story_id=12345,
            title="Alert Story",
            url="https://example.com",
            hn_url="https://news.ycombinator.com/item?id=12345",
            score=500,
            comments=100,
            score_velocity=200.0,
            comment_velocity=50.0,
            benchmark_at_trigger=100.0,
            trigger_type="score",
            triggered_at=now,
        )
        
        assert alert.story_id == 12345
        assert alert.title == "Alert Story"
        assert alert.trigger_type == "score"
        assert alert.score_velocity == 200.0
        assert alert.benchmark_at_trigger == 100.0
    
    def test_alert_trigger_types(self):
        """Test alert accepts both score and comment trigger types."""
        now = datetime.now(timezone.utc)
        
        score_alert = Alert(
            story_id=1,
            title="Score Alert",
            url=None,
            hn_url="",
            score=100,
            comments=10,
            score_velocity=100.0,
            comment_velocity=10.0,
            benchmark_at_trigger=50.0,
            trigger_type="score",
            triggered_at=now,
        )
        assert score_alert.trigger_type == "score"
        
        comment_alert = Alert(
            story_id=2,
            title="Comment Alert",
            url=None,
            hn_url="",
            score=50,
            comments=100,
            score_velocity=10.0,
            comment_velocity=100.0,
            benchmark_at_trigger=50.0,
            trigger_type="comment",
            triggered_at=now,
        )
        assert comment_alert.trigger_type == "comment"


class TestBenchmark:
    """Tests for Benchmark model."""
    
    def test_benchmark_defaults(self):
        """Test benchmark default values."""
        now = datetime.now(timezone.utc)
        benchmark = Benchmark(last_updated=now)
        
        assert benchmark.score_benchmark == 0.0
        assert benchmark.comment_benchmark == 0.0
        assert benchmark.stories_in_window == 0
    
    def test_benchmark_creation(self):
        """Test benchmark with values."""
        now = datetime.now(timezone.utc)
        benchmark = Benchmark(
            score_benchmark=150.0,
            comment_benchmark=30.0,
            last_updated=now,
            stories_in_window=5,
        )
        
        assert benchmark.score_benchmark == 150.0
        assert benchmark.comment_benchmark == 30.0
        assert benchmark.stories_in_window == 5
