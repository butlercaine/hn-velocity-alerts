"""Tests for outlier detection."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from hn_alerts.benchmark import BenchmarkComparator
from hn_alerts.models import Story


class TestOutlierDetection:
    """Tests for outlier detection based on velocity > 3x smoothed."""
    
    def test_not_outlier_below_3x(self):
        """Raw velocity = 2x smoothed: NOT outlier (below 3x threshold)."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Below Threshold",
            score=200,
            comments=20,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=200.0,  # 2x the smoothed
            smoothed_score_velocity=100.0,
            comment_velocity=20.0,
            smoothed_comment_velocity=10.0,
        )
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.outlier_multiplier = 3.0
        
        outliers = comparator.detect_outliers({1: story})
        
        assert outliers == 0
        assert story.is_outlier is False
    
    def test_not_outlier_at_exactly_3x(self):
        """Raw velocity = 3x smoothed: NOT outlier (threshold is strictly greater than)."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Exactly 3x",
            score=300,
            comments=30,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=300.0,  # Exactly 3x
            smoothed_score_velocity=100.0,
            comment_velocity=30.0,
            smoothed_comment_velocity=10.0,
        )
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.outlier_multiplier = 3.0
        
        outliers = comparator.detect_outliers({1: story})
        
        assert outliers == 0
        assert story.is_outlier is False
    
    def test_is_outlier_above_3x(self):
        """Raw velocity = 3.1x smoothed: IS outlier."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Above 3x",
            score=310,
            comments=31,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=310.0,  # 3.1x
            smoothed_score_velocity=100.0,
            comment_velocity=31.0,
            smoothed_comment_velocity=10.0,
            velocity_history=[
                {"score_v": 100.0, "comment_v": 10.0, "time": now.isoformat()},
                {"score_v": 310.0, "comment_v": 31.0, "time": now.isoformat()},
            ],
        )
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.outlier_multiplier = 3.0
        
        outliers = comparator.detect_outliers({1: story})
        
        # Both score and comment velocities are > 3x threshold
        assert outliers == 2
        assert story.is_outlier is True
    
    def test_is_outlier_10x(self):
        """Raw velocity = 10x smoothed: IS outlier."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="10x Outlier",
            score=1000,
            comments=100,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=1000.0,  # 10x
            smoothed_score_velocity=100.0,
            comment_velocity=100.0,
            smoothed_comment_velocity=10.0,
            velocity_history=[
                {"score_v": 100.0, "comment_v": 10.0, "time": now.isoformat()},
                {"score_v": 1000.0, "comment_v": 100.0, "time": now.isoformat()},
            ],
        )
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.outlier_multiplier = 3.0
        
        outliers = comparator.detect_outliers({1: story})
        
        assert outliers == 2  # Both score and comment are outliers
        assert story.is_outlier is True
    
    def test_smoothed_zero_skips_check(self):
        """Smoothed velocity = 0: outlier check skipped (avoid division issues)."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Zero Smoothed",
            score=100,
            comments=10,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=100.0,
            smoothed_score_velocity=0.0,  # Zero smoothed
            comment_velocity=10.0,
            smoothed_comment_velocity=0.0,
        )
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.outlier_multiplier = 3.0
        
        outliers = comparator.detect_outliers({1: story})
        
        # Should not raise division error, should not flag as outlier
        assert outliers == 0
        assert story.is_outlier is False
    
    def test_outliers_excluded_from_benchmark(self):
        """Outlier stories excluded from benchmark computation."""
        now = datetime.now(timezone.utc)
        
        stories = {
            1: Story(
                story_id=1,
                title="Normal",
                score=100,
                comments=10,
                created_at=now - timedelta(days=1),
                snapshot_time=now,
                score_velocity=100.0,
                smoothed_score_velocity=90.0,
                peak_score_velocity=100.0,
                is_outlier=False,
            ),
            2: Story(
                story_id=2,
                title="Outlier",
                score=1000,
                comments=100,
                created_at=now - timedelta(days=2),
                snapshot_time=now,
                score_velocity=1000.0,
                smoothed_score_velocity=100.0,
                peak_score_velocity=1000.0,
                is_outlier=True,  # Pre-marked as outlier
            ),
        }
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        comparator.state_manager = MagicMock()
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Should exclude the outlier
        assert score_bench == 100.0
        assert count == 1
    
    def test_outliers_still_trigger_alerts(self):
        """Outlier stories can still trigger alerts (they are tracked, just excluded from benchmark)."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Outlier Alert",
            score=500,
            comments=100,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=500.0,
            smoothed_score_velocity=100.0,  # 5x = outlier
            comment_velocity=100.0,
            smoothed_comment_velocity=50.0,  # 2x = not outlier
            peak_score_velocity=500.0,
            peak_comment_velocity=100.0,
            is_outlier=True,
        )
        
        # Even though it's an outlier, it can still trigger alerts
        # The key is that outliers are excluded from BENCHMARK but can still alert
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.state_manager = MagicMock()
        
        # Benchmark is low (say 50), story velocity is 500 (10x benchmark)
        score_bench = 50.0
        comment_bench = 30.0
        
        alerts = comparator.evaluate_alerts({1: story}, score_bench, comment_bench)
        
        # Should trigger an alert since 500 > 1.5 * 50 = 75
        assert len(alerts) >= 1
        assert story.alerted_score is True
    
    def test_multiple_outliers_detected(self):
        """Multiple outliers in a single batch are detected."""
        now = datetime.now(timezone.utc)
        
        stories = {}
        
        for i in range(3):
            stories[i + 1] = Story(
                story_id=i + 1,
                title=f"Outlier {i}",
                score=1000,
                comments=100,
                created_at=now - timedelta(hours=i + 1),
                snapshot_time=now,
                score_velocity=500.0 + i * 100,
                smoothed_score_velocity=100.0,  # All 3x+
                comment_velocity=100.0,
                smoothed_comment_velocity=10.0,
                velocity_history=[
                    {"score_v": 100.0, "comment_v": 10.0, "time": now.isoformat()},
                    {"score_v": 500.0 + i * 100, "comment_v": 100.0, "time": now.isoformat()},
                ],
            )
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.outlier_multiplier = 3.0
        
        outliers = comparator.detect_outliers(stories)
        
        assert outliers == 6  # 3 stories x 2 (score + comment each)
        for story in stories.values():
            assert story.is_outlier is True
    
    def test_insufficient_history_skips_detection(self):
        """Stories with insufficient velocity history skip outlier detection."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="No History",
            score=100,
            comments=10,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=500.0,
            smoothed_score_velocity=100.0,
            velocity_history=[],  # No history
        )
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.outlier_multiplier = 3.0
        
        outliers = comparator.detect_outliers({1: story})
        
        # Should skip due to insufficient history
        assert outliers == 0
        assert story.is_outlier is False
    
    def test_single_history_point_skips(self):
        """Stories with only 1 velocity history point skip outlier detection."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Single History",
            score=100,
            comments=10,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            score_velocity=500.0,
            smoothed_score_velocity=100.0,
            velocity_history=[
                {"score_v": 100.0, "comment_v": 10.0, "time": now.isoformat()}
            ],  # Only 1 point
        )
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.config = MagicMock()
        comparator.config.velocity.outlier_multiplier = 3.0
        
        outliers = comparator.detect_outliers({1: story})
        
        # Should skip due to insufficient history (< 2 points)
        assert outliers == 0
