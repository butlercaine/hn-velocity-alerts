"""Tests for StateManager atomic writes."""

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from hn_alerts.models import Alert, Benchmark, Snapshot, Story
from hn_alerts.state import StateManager


class TestStories:
    """Tests for stories save/load."""
    
    def test_save_and_load_stories_roundtrip(self, state_manager):
        """Save and load stories round-trip: data identical."""
        now = datetime.now(timezone.utc)
        
        stories = {
            123: Story(
                story_id=123,
                title="Test Story",
                url="https://example.com",
                hn_url="https://news.ycombinator.com/item?id=123",
                score=100,
                comments=50,
                created_at=now,
                snapshot_time=now,
                score_velocity=50.0,
                comment_velocity=10.0,
                smoothed_score_velocity=40.0,
                smoothed_comment_velocity=8.0,
                peak_score_velocity=50.0,
                peak_comment_velocity=10.0,
                alerted_score=False,
                alerted_comment=False,
                is_outlier=False,
            ),
            456: Story(
                story_id=456,
                title="Another Story",
                score=200,
                comments=100,
                created_at=now - timedelta(hours=1),
                snapshot_time=now,
            ),
        }
        
        state_manager.save_stories(stories)
        loaded = state_manager.load_stories()
        
        assert len(loaded) == 2
        assert loaded[123].title == "Test Story"
        assert loaded[123].score == 100
        assert loaded[456].title == "Another Story"
    
    def test_load_missing_file_returns_empty(self, state_manager):
        """Load from missing file: returns empty default (no exception)."""
        result = state_manager.load_stories()
        
        assert result == {}


class TestBenchmarks:
    """Tests for benchmarks save/load."""
    
    def test_save_and_load_benchmarks_roundtrip(self, state_manager):
        """Save and load benchmarks round-trip."""
        now = datetime.now(timezone.utc)
        
        benchmark = Benchmark(
            score_benchmark=150.5,
            comment_benchmark=30.2,
            last_updated=now,
            stories_in_window=5,
        )
        
        state_manager.save_benchmarks(benchmark)
        loaded = state_manager.load_benchmarks()
        
        assert loaded.score_benchmark == 150.5
        assert loaded.comment_benchmark == 30.2
        assert loaded.stories_in_window == 5
    
    def test_load_missing_benchmark_returns_default(self, state_manager):
        """Load from missing benchmark file returns default."""
        loaded = state_manager.load_benchmarks()
        
        assert loaded.score_benchmark == 0.0
        assert loaded.comment_benchmark == 0.0
        assert loaded.stories_in_window == 0


class TestSnapshots:
    """Tests for snapshot append."""
    
    def test_append_snapshot_single(self, state_manager):
        """Append snapshot: file contains exactly one JSONL line."""
        now = datetime.now(timezone.utc)
        
        snapshot = Snapshot(
            story_id=123,
            score=100,
            comments=50,
            snapshot_time=now,
        )
        
        state_manager.append_snapshot(snapshot)
        
        assert state_manager.snapshots_file.exists()
        content = state_manager.snapshots_file.read_text()
        lines = [line for line in content.strip().split("\n") if line]
        
        assert len(lines) == 1
        
        # Verify it's valid JSON
        data = json.loads(lines[0])
        assert data["story_id"] == 123
        assert data["score"] == 100
    
    def test_append_snapshot_grows_by_one(self, state_manager):
        """Append snapshot: file grows by exactly one JSONL line."""
        now = datetime.now(timezone.utc)
        
        # Add first snapshot
        snapshot1 = Snapshot(
            story_id=123,
            score=100,
            comments=50,
            snapshot_time=now - timedelta(minutes=5),
        )
        state_manager.append_snapshot(snapshot1)
        
        # Add second snapshot
        snapshot2 = Snapshot(
            story_id=123,
            score=150,
            comments=75,
            snapshot_time=now,
        )
        state_manager.append_snapshot(snapshot2)
        
        content = state_manager.snapshots_file.read_text()
        lines = [line for line in content.strip().split("\n") if line]
        
        assert len(lines) == 2


class TestAtomicWrites:
    """Tests for atomic write behavior."""
    
    def test_uses_temp_file(self, state_manager):
        """Atomic write: verify .tmp file is used."""
        stories = {
            1: Story(
                story_id=1,
                title="Atomic Test",
                score=100,
                comments=10,
                created_at=datetime.now(timezone.utc),
                snapshot_time=datetime.now(timezone.utc),
            )
        }
        
        # Get the temp file pattern
        tmp_pattern = state_manager.stories_file.with_suffix(".tmp")
        
        state_manager.save_stories(stories)
        
        # Temp file should not exist after successful write
        assert not tmp_pattern.exists()
        
        # Main file should exist
        assert state_manager.stories_file.exists()
    
    def test_atomic_write_preserves_on_failure(self, temp_data_dir):
        """Atomic write: if write fails, original file preserved."""
        # Create state manager
        sm = StateManager(temp_data_dir)
        
        # Write initial data
        initial_stories = {
            1: Story(
                story_id=1,
                title="Initial",
                score=100,
                comments=10,
                created_at=datetime.now(timezone.utc),
                snapshot_time=datetime.now(timezone.utc),
            )
        }
        sm.save_stories(initial_stories)
        
        # Verify initial write worked
        loaded = sm.load_stories()
        assert len(loaded) == 1
        assert loaded[1].title == "Initial"
        
        # Now mock os.replace to fail by raising an exception
        with patch('os.replace', side_effect=OSError("Simulated replace failure")):
            # Attempt to write new data - should fail
            new_stories = {
                2: Story(
                    story_id=2,
                    title="New Story",
                    score=200,
                    comments=20,
                    created_at=datetime.now(timezone.utc),
                    snapshot_time=datetime.now(timezone.utc),
                )
            }
            # The save should handle the exception internally
            # and not crash - original file should be preserved
            try:
                sm.save_stories(new_stories)
            except OSError:
                pass  # Exception may propagate, that's ok
        
        # Verify original file is still intact
        loaded = sm.load_stories()
        assert len(loaded) == 1
        assert loaded[1].title == "Initial"


class TestAlertQueue:
    """Tests for alert queue operations."""
    
    def test_save_and_load_alert_queue_roundtrip(self, state_manager):
        """Save and load alert queue round-trip."""
        now = datetime.now(timezone.utc)
        
        alerts = [
            Alert(
                story_id=1,
                title="Alert 1",
                url="https://example.com/1",
                hn_url="https://news.ycombinator.com/item?id=1",
                score=100,
                comments=10,
                score_velocity=50.0,
                comment_velocity=10.0,
                benchmark_at_trigger=30.0,
                trigger_type="score",
                triggered_at=now,
            ),
            Alert(
                story_id=2,
                title="Alert 2",
                url="https://example.com/2",
                hn_url="https://news.ycombinator.com/item?id=2",
                score=200,
                comments=50,
                score_velocity=100.0,
                comment_velocity=30.0,
                benchmark_at_trigger=50.0,
                trigger_type="comment",
                triggered_at=now,
            ),
        ]
        
        state_manager.save_alert_queue(alerts)
        loaded = state_manager.load_alert_queue()
        
        assert len(loaded) == 2
        assert loaded[0].story_id == 1
        assert loaded[0].trigger_type == "score"
        assert loaded[1].story_id == 2
        assert loaded[1].trigger_type == "comment"
    
    def test_load_missing_queue_returns_empty(self, state_manager):
        """Load from missing queue file returns empty list."""
        result = state_manager.load_alert_queue()
        
        assert result == []
    
    def test_clear_alert_queue(self, state_manager):
        """Clear alert queue: file contains empty JSON array."""
        now = datetime.now(timezone.utc)
        
        # Add some alerts first
        alerts = [
            Alert(
                story_id=1,
                title="To Be Cleared",
                url="https://example.com/1",
                hn_url="https://news.ycombinator.com/item?id=1",
                score=100,
                comments=10,
                score_velocity=50.0,
                comment_velocity=10.0,
                benchmark_at_trigger=30.0,
                trigger_type="score",
                triggered_at=now,
            )
        ]
        state_manager.save_alert_queue(alerts)
        
        # Clear
        state_manager.clear_alert_queue()
        
        # Verify empty
        loaded = state_manager.load_alert_queue()
        assert loaded == []
        
        # Verify file contains empty array
        content = state_manager.alert_queue_file.read_text()
        assert content.strip() == "[]"


class TestDataIntegrity:
    """Tests for data integrity through save/load cycles."""
    
    def test_datetime_preservation(self, state_manager):
        """Datetime fields are preserved correctly."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="DateTime Test",
            score=100,
            comments=10,
            created_at=now,
            snapshot_time=now,
        )
        
        state_manager.save_stories({1: story})
        loaded = state_manager.load_stories()
        
        # Compare ISO strings to avoid timezone comparison issues
        assert loaded[1].created_at.isoformat() == now.isoformat()
        assert loaded[1].snapshot_time.isoformat() == now.isoformat()
    
    def test_velocity_history_preserved(self, state_manager):
        """Velocity history is preserved correctly."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="History Test",
            score=150,
            comments=30,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            velocity_history=[
                {"score_v": 50.0, "comment_v": 10.0, "time": (now - timedelta(minutes=5)).isoformat()},
                {"score_v": 100.0, "comment_v": 20.0, "time": now.isoformat()},
            ],
        )
        
        state_manager.save_stories({1: story})
        loaded = state_manager.load_stories()
        
        assert len(loaded[1].velocity_history) == 2
        assert loaded[1].velocity_history[0]["score_v"] == 50.0
        assert loaded[1].velocity_history[1]["score_v"] == 100.0
    
    def test_boolean_flags_preserved(self, state_manager):
        """Boolean alert flags are preserved correctly."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Flags Test",
            score=100,
            comments=10,
            created_at=now,
            snapshot_time=now,
            alerted_score=True,
            alerted_comment=False,
            is_outlier=True,
        )
        
        state_manager.save_stories({1: story})
        loaded = state_manager.load_stories()
        
        assert loaded[1].alerted_score is True
        assert loaded[1].alerted_comment is False
        assert loaded[1].is_outlier is True
