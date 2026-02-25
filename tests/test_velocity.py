"""Tests for velocity calculation."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from hn_alerts.models import Story
from hn_alerts.velocity import VelocityCalculator


class TestVelocityCalculation:
    """Tests for velocity calculation with known inputs."""
    
    def test_velocity_known_input_5min_delta(self):
        """Story with 2 snapshots 5 minutes apart: score 100 -> 200 = 1200/hr."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Test Story",
            score=200,
            comments=20,
            created_at=now - timedelta(minutes=10),
            snapshot_time=now,
            velocity_history=[
                {
                    "score_v": 1200.0,
                    "comment_v": 120.0,
                    "time": (now - timedelta(minutes=5)).isoformat(),
                    "prev_score": 100,
                    "prev_comments": 10,
                }
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        calc.calculate_velocities({1: story})
        
        assert story.score_velocity == 1200.0
        assert story.comment_velocity == 120.0
    
    def test_velocity_zero_delta_time(self):
        """Story with 0 delta_time: velocity calculation skipped."""
        now = datetime.now(timezone.utc)
        
        # Same timestamp = zero delta time
        same_time = now
        
        story = Story(
            story_id=1,
            title="Zero Delta Test",
            score=200,
            comments=20,
            created_at=now - timedelta(minutes=10),
            snapshot_time=same_time,
            velocity_history=[
                {
                    "score_v": 0.0,
                    "comment_v": 0.0,
                    "time": same_time.isoformat(),
                    "prev_score": 100,
                    "prev_comments": 10,
                }
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        result = calc.compute_and_store_velocity(story, 200, 20, same_time)
        
        # Should return False when delta_time <= 0
        assert result is False
    
    def test_velocity_negative_delta_clock_skew(self):
        """Story with negative delta (clock skew): velocity calculation skipped."""
        now = datetime.now(timezone.utc)
        
        # Previous time is in the future (clock skew)
        prev_time = now + timedelta(minutes=5)
        
        story = Story(
            story_id=1,
            title="Clock Skew Test",
            score=100,
            comments=10,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            velocity_history=[
                {
                    "score_v": 0.0,
                    "comment_v": 0.0,
                    "time": prev_time.isoformat(),
                    "prev_score": 50,
                    "prev_comments": 5,
                }
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        result = calc.compute_and_store_velocity(story, 100, 10, now)
        
        # Should return False when delta_time <= 0
        assert result is False
    
    def test_velocity_zero_score_change(self):
        """Story with zero score change: velocity = 0."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Zero Change Test",
            score=100,
            comments=10,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            velocity_history=[
                {
                    "score_v": 0.0,
                    "comment_v": 0.0,
                    "time": (now - timedelta(minutes=5)).isoformat(),
                    "prev_score": 100,  # Same as current
                    "prev_comments": 10,
                }
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        calc.calculate_velocities({1: story})
        
        assert story.score_velocity == 0.0
        assert story.comment_velocity == 0.0


class TestRollingAverage:
    """Tests for rolling average smoothing."""
    
    def test_rolling_average_single_point(self):
        """1 data point: smoothed = raw velocity."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Single Point Test",
            score=110,
            comments=11,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=100.0,
            comment_velocity=20.0,
            velocity_history=[
                {
                    "score_v": 100.0,
                    "comment_v": 20.0,
                    "time": now.isoformat(),
                    "prev_score": 100,
                    "prev_comments": 10,
                }
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        calc.calculate_velocities({1: story})
        
        assert story.smoothed_score_velocity == 100.0
        assert story.smoothed_comment_velocity == 20.0
    
    def test_rolling_average_three_points(self):
        """3 data points: smoothed = mean of 3."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Three Points Test",
            score=130,
            comments=13,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=120.0,
            comment_velocity=24.0,
            velocity_history=[
                {"score_v": 100.0, "comment_v": 20.0, "time": now.isoformat(), "prev_score": 100, "prev_comments": 10},
                {"score_v": 110.0, "comment_v": 22.0, "time": now.isoformat(), "prev_score": 105, "prev_comments": 11},
                {"score_v": 120.0, "comment_v": 24.0, "time": now.isoformat(), "prev_score": 110, "prev_comments": 12},
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        calc.calculate_velocities({1: story})
        
        # Average of 100, 110, 120 = 110
        assert story.smoothed_score_velocity == 110.0
        # Average of 20, 22, 24 = 22
        assert story.smoothed_comment_velocity == 22.0
    
    def test_rolling_average_six_points(self):
        """6 data points: smoothed = mean of all 6."""
        now = datetime.now(timezone.utc)
        
        history = [
            {"score_v": float(i * 10), "comment_v": float(i * 2), "time": now.isoformat(), "prev_score": 100 + i, "prev_comments": 10 + i}
            for i in range(1, 7)
        ]
        
        story = Story(
            story_id=1,
            title="Six Points Test",
            score=160,
            comments=16,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=60.0,
            comment_velocity=12.0,
            velocity_history=history,
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        calc.calculate_velocities({1: story})
        
        # Average of 10, 20, 30, 40, 50, 60 = 35
        assert story.smoothed_score_velocity == 35.0
        # Average of 2, 4, 6, 8, 10, 12 = 7
        assert story.smoothed_comment_velocity == 7.0
    
    def test_rolling_average_seven_points_eviction(self):
        """7 data points: only last 6 used; first point evicted."""
        now = datetime.now(timezone.utc)
        
        # 7 entries - first one should be evicted
        history = [
            {"score_v": float(i * 10), "comment_v": float(i * 2), "time": now.isoformat(), "prev_score": 100 + i, "prev_comments": 10 + i}
            for i in range(1, 8)
        ]
        
        story = Story(
            story_id=1,
            title="Seven Points Test",
            score=170,
            comments=17,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=70.0,
            comment_velocity=14.0,
            velocity_history=history,
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        calc.calculate_velocities({1: story})
        
        # After adding the 7th, first one should be evicted
        # Average of 20, 30, 40, 50, 60, 70 = 45
        assert story.smoothed_score_velocity == 45.0
        # Average of 4, 6, 8, 10, 12, 14 = 9
        assert story.smoothed_comment_velocity == 9.0
    
    def test_velocity_history_max_six_entries(self):
        """Verify velocity_history list never exceeds 6 entries."""
        now = datetime.now(timezone.utc)
        
        # Start with 5 entries with different timestamps
        history = [
            {"score_v": float(i * 10), "comment_v": float(i * 2), "time": (now - timedelta(minutes=5*i)).isoformat(), "prev_score": 100 + i, "prev_comments": 10 + i}
            for i in range(1, 6)
        ]
        
        story = Story(
            story_id=1,
            title="Max Entries Test",
            score=150,
            comments=15,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=50.0,
            comment_velocity=10.0,
            velocity_history=history,
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        
        # Add a new velocity at a later time
        later_time = now + timedelta(minutes=5)
        calc.compute_and_store_velocity(story, 160, 16, later_time)
        
        # Should still be 6 (trims to max window size)
        assert len(story.velocity_history) == 6
        
        # Add another - should evict oldest
        calc.compute_and_store_velocity(story, 170, 17, now)
        
        # Should still be 6
        assert len(story.velocity_history) == 6


class TestPeakTracking:
    """Tests for peak velocity tracking."""
    
    def test_new_peak_updates_stored(self):
        """New peak updates stored peak."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="New Peak Test",
            score=150,
            comments=15,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            peak_score_velocity=100.0,
            peak_comment_velocity=20.0,
            velocity_history=[
                {"score_v": 150.0, "comment_v": 30.0, "time": now.isoformat(), "prev_score": 100, "prev_comments": 10},
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        calc.calculate_velocities({1: story})
        
        assert story.peak_score_velocity == 150.0
        assert story.peak_comment_velocity == 30.0
    
    def test_lower_velocity_does_not_update_peak(self):
        """Lower velocity does not update stored peak."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Lower Peak Test",
            score=110,
            comments=11,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            peak_score_velocity=100.0,
            peak_comment_velocity=20.0,
            velocity_history=[
                {"score_v": 50.0, "comment_v": 10.0, "time": now.isoformat(), "prev_score": 100, "prev_comments": 10},
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        calc.calculate_velocities({1: story})
        
        # Peak should remain at 100
        assert story.peak_score_velocity == 100.0
        assert story.peak_comment_velocity == 20.0
    
    def test_peak_persists_across_cycles(self):
        """Peak persists across multiple poll cycles."""
        now = datetime.now(timezone.utc)
        
        # First cycle - peak is 100
        story = Story(
            story_id=1,
            title="Peak Persist Test",
            score=110,
            comments=11,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            peak_score_velocity=100.0,
            peak_comment_velocity=20.0,
            velocity_history=[
                {"score_v": 80.0, "comment_v": 16.0, "time": now.isoformat(), "prev_score": 100, "prev_comments": 10},
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        
        # First calculation - smoothed is lower than peak
        calc.calculate_velocities({1: story})
        assert story.peak_score_velocity == 100.0
        
        # New data point - smoothed becomes higher than peak
        story.velocity_history.append({
            "score_v": 150.0,
            "comment_v": 30.0,
            "time": now.isoformat(),
            "prev_score": 110,
            "prev_comments": 11,
        })
        
        calc.calculate_velocities({1: story})
        
        # Peak should update to 150
        assert story.peak_score_velocity == 150.0


class TestComputeAndStoreVelocity:
    """Tests for compute_and_store_velocity method."""
    
    def test_first_data_point_returns_false(self):
        """First data point cannot compute velocity."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="First Point",
            score=100,
            comments=10,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            velocity_history=[],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        result = calc.compute_and_store_velocity(story, 100, 10, now)
        
        # Should add initial zero velocity but return False
        assert result is False
        assert len(story.velocity_history) == 1
        assert story.velocity_history[0]["score_v"] == 0.0
    
    def test_second_data_point_computes_velocity(self):
        """Second data point can compute velocity."""
        now = datetime.now(timezone.utc)
        five_min_ago = now - timedelta(minutes=5)
        
        story = Story(
            story_id=1,
            title="Second Point",
            score=200,
            comments=20,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            velocity_history=[
                {
                    "score_v": 0.0,
                    "comment_v": 0.0,
                    "time": five_min_ago.isoformat(),
                    "prev_score": 100,
                    "prev_comments": 10,
                }
            ],
        )
        
        calc = VelocityCalculator(smoothing_window=6)
        result = calc.compute_and_store_velocity(story, 200, 20, now)
        
        # Should compute velocity and return True
        assert result is True
        assert len(story.velocity_history) == 2
        # (200-100) / (5/60) = 100 / (1/12) = 1200/hr
        assert story.velocity_history[-1]["score_v"] == 1200.0
