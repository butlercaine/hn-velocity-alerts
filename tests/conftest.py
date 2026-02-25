"""Shared pytest fixtures for HN Alerts tests."""

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hn_alerts.config import get_config
from hn_alerts.models import Alert, Benchmark, Snapshot, Story
from hn_alerts.state import StateManager
from hn_alerts.velocity import VelocityCalculator


@pytest.fixture
def temp_data_dir():
    """Create a temporary data directory for tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def state_manager(temp_data_dir):
    """Create a StateManager with temporary storage."""
    return StateManager(temp_data_dir)


@pytest.fixture
def velocity_calculator():
    """Create a VelocityCalculator with default settings."""
    return VelocityCalculator(smoothing_window=6)


@pytest.fixture
def sample_story():
    """Create a sample Story for testing."""
    return Story(
        story_id=12345,
        title="Test Story",
        url="https://example.com/test",
        hn_url="https://news.ycombinator.com/item?id=12345",
        score=100,
        comments=10,
        created_at=datetime.now(timezone.utc),
        snapshot_time=datetime.now(timezone.utc),
    )


@pytest.fixture
def sample_stories_dict():
    """Create a dictionary of sample stories."""
    now = datetime.now(timezone.utc)
    stories = {}
    
    # Create 5 stories with different ages and velocities
    for i in range(5):
        story_id = 10000 + i
        created = now - timedelta(days=i)
        stories[story_id] = Story(
            story_id=story_id,
            title=f"Story {i}",
            url=f"https://example.com/{i}",
            hn_url=f"https://news.ycombinator.com/item?id={story_id}",
            score=100 + i * 10,
            comments=10 + i,
            created_at=created,
            snapshot_time=now,
            peak_score_velocity=100.0 + i * 20,
            peak_comment_velocity=20.0 + i * 5,
        )
    
    return stories


@pytest.fixture
def mock_config():
    """Create a mock config for testing."""
    config = MagicMock()
    config.velocity.smoothing_window = 6
    config.velocity.benchmark_days = 7
    config.velocity.threshold_multiplier = 1.5
    config.velocity.outlier_multiplier = 3.0
    config.cold_start.enabled = True
    config.cold_start.observation_days = 7
    config.cold_start.fixed_threshold = {"score_velocity": 50, "comment_velocity": 10}
    return config


@pytest.fixture
def mock_hn_api_response():
    """Create mock HN API response data."""
    now = datetime.now(timezone.utc)
    
    def make_story(story_id, score, comments, hours_ago=0):
        return {
            "id": story_id,
            "title": f"Test Story {story_id}",
            "url": f"https://example.com/{story_id}",
            "score": score,
            "descendants": comments,
            "time": int((now - timedelta(hours=hours_ago)).timestamp()),
            "deleted": False,
            "dead": False,
        }
    
    return {
        "topstories": [100 + i for i in range(20)],
        "newstories": [200 + i for i in range(20)],
        "stories": [
            make_story(100 + i, 100 + i * 10, 10 + i, hours_ago=i % 10)
            for i in range(20)
        ],
    }


@pytest.fixture
def stories_with_velocity_history():
    """Create stories with velocity history for testing."""
    now = datetime.now(timezone.utc)
    stories = {}
    
    for i in range(5):
        story_id = 30000 + i
        history = []
        
        # Create velocity history with known values
        for j in range(6):
            history.append({
                "score_v": 100.0 * (j + 1),
                "comment_v": 20.0 * (j + 1),
                "time": (now - timedelta(minutes=30 * (5 - j))).isoformat(),
                "prev_score": 100 + j * 10,
                "prev_comments": 10 + j * 2,
            })
        
        stories[story_id] = Story(
            story_id=story_id,
            title=f"Story with History {i}",
            url=f"https://example.com/hist{i}",
            hn_url=f"https://news.ycombinator.com/item?id={story_id}",
            score=150 + i * 10,
            comments=20 + i * 3,
            created_at=now - timedelta(hours=2),
            snapshot_time=now,
            score_velocity=600.0,  # Last velocity
            comment_velocity=120.0,
            smoothed_score_velocity=350.0,  # Average of all 6
            smoothed_comment_velocity=70.0,
            peak_score_velocity=600.0,
            peak_comment_velocity=120.0,
            velocity_history=history,
        )
    
    return stories


@pytest.fixture
def alert_queue_sample():
    """Create sample alerts for testing."""
    now = datetime.now(timezone.utc)
    return [
        Alert(
            story_id=40001,
            title="High Velocity Story 1",
            url="https://example.com/hv1",
            hn_url="https://news.ycombinator.com/item?id=40001",
            score=500,
            comments=100,
            score_velocity=200.0,
            comment_velocity=50.0,
            benchmark_at_trigger=100.0,
            trigger_type="score",
            triggered_at=now - timedelta(hours=1),
        ),
        Alert(
            story_id=40002,
            title="High Velocity Story 2",
            url="https://example.com/hv2",
            hn_url="https://news.ycombinator.com/item?id=40002",
            score=300,
            comments=200,
            score_velocity=150.0,
            comment_velocity=80.0,
            benchmark_at_trigger=80.0,
            trigger_type="comment",
            triggered_at=now - timedelta(minutes=30),
        ),
    ]
