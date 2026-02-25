"""Tests for benchmark computation."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from hn_alerts.benchmark import BenchmarkComparator
from hn_alerts.models import Story
from hn_alerts.state import StateManager


@pytest.fixture
def benchmark_comparator(state_manager):
    """Create a BenchmarkComparator with test state manager."""
    return BenchmarkComparator(state_manager)


class TestBenchmarkWindow:
    """Tests for 7-day benchmark window."""
    
    def test_stories_within_7_days_contribute(self, temp_data_dir):
        """Stories within 7 days contribute to benchmark."""
        now = datetime.now(timezone.utc)
        stories = {}
        
        # Create stories within 7 days
        for i in range(3):
            story_id = 1000 + i
            stories[story_id] = Story(
                story_id=story_id,
                title=f"Story {i}",
                score=100,
                comments=10,
                created_at=now - timedelta(days=i),  # 0, 1, 2 days ago
                snapshot_time=now,
                peak_score_velocity=100.0 + i * 50,
                peak_comment_velocity=20.0 + i * 10,
            )
        
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Should use max peak = 200
        assert score_bench == 200.0
        assert count == 3
    
    def test_stories_older_than_7_days_excluded(self, temp_data_dir):
        """Stories older than 7 days are excluded."""
        now = datetime.now(timezone.utc)
        stories = {}
        
        # Create stories - some within 7 days, some older
        stories[1] = Story(
            story_id=1,
            title="Fresh Story",
            score=100,
            comments=10,
            created_at=now - timedelta(days=3),
            snapshot_time=now,
            peak_score_velocity=500.0,  # Very high
            peak_comment_velocity=100.0,
        )

        stories[2] = Story(
            story_id=2,
            title="Old Story",
            score=100,
            comments=10,
            created_at=now - timedelta(days=10),  # Older than 7 days
            snapshot_time=now,
            peak_score_velocity=1000.0,  # Even higher but should be excluded
            peak_comment_velocity=200.0,
        )
        
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Should use max peak = 500 (story 1 only)
        assert score_bench == 500.0
        assert count == 1
    
    def test_benchmark_uses_max_peak(self, temp_data_dir):
        """Benchmark = max(peak_velocity) across eligible stories."""
        now = datetime.now(timezone.utc)
        stories = {}

        stories[1] = Story(
            story_id=1,
            title="Low Peak",
            score=100,
            comments=10,
            created_at=now - timedelta(days=1),
            snapshot_time=now,
            peak_score_velocity=100.0,
            peak_comment_velocity=20.0,
        )

        stories[2] = Story(
            story_id=2,
            title="High Peak",
            score=100,
            comments=10,
            created_at=now - timedelta(days=2),
            snapshot_time=now,
            peak_score_velocity=500.0,  # Max
            peak_comment_velocity=100.0,
        )

        stories[3] = Story(
            story_id=3,
            title="Medium Peak",
            score=100,
            comments=10,
            created_at=now - timedelta(days=3),
            snapshot_time=now,
            peak_score_velocity=300.0,
            peak_comment_velocity=60.0,
        )
        
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        assert score_bench == 500.0  # Max of 100, 300, 500
        assert count == 3
    
    def test_empty_story_set_benchmark_zero(self, temp_data_dir):
        """Empty story set: benchmark = 0.0."""
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks({})
        
        assert score_bench == 0.0
        assert comment_bench == 0.0
        assert count == 0
    
    def test_single_story_benchmark_is_its_peak(self, temp_data_dir):
        """Single story: benchmark = that story's peak velocity."""
        now = datetime.now(timezone.utc)
        story = Story(
            story_id=1,
            title="Only Story",
            score=100,
            comments=10,
            created_at=now - timedelta(days=1),
            snapshot_time=now,
            peak_score_velocity=250.0,
            peak_comment_velocity=50.0,
        )
        
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks({1: story})
        
        assert score_bench == 250.0
        assert count == 1


class TestBenchmarkBoundary:
    """Tests for benchmark window boundaries."""
    
    def test_story_at_exactly_7_days_included(self, temp_data_dir):
        """Story at exactly 7 days old: included (boundary)."""
        now = datetime.now(timezone.utc)

        # Exactly 7 days old
        story = Story(
            story_id=1,
            title="Boundary Story",
            score=100,
            comments=10,
            created_at=now - timedelta(days=7),
            snapshot_time=now,
            peak_score_velocity=100.0,
            peak_comment_velocity=20.0,
        )
        
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks({1: story})
        
        assert score_bench == 100.0
        assert count == 1
    
    def test_story_older_than_7_days_excluded(self, temp_data_dir):
        """Story at 7 days + 1 second: excluded."""
        now = datetime.now(timezone.utc)

        # Just over 7 days old
        story = Story(
            story_id=1,
            title="Over Boundary Story",
            score=100,
            comments=10,
            created_at=now - timedelta(days=7, seconds=1),
            snapshot_time=now,
            peak_score_velocity=100.0,
            peak_comment_velocity=20.0,
        )
        
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks({1: story})
        
        assert score_bench == 0.0
        assert count == 0
    
    def test_after_eviction_benchmark_recalculates(self, temp_data_dir):
        """After eviction, benchmark recalculates without evicted story."""
        now = datetime.now(timezone.utc)

        # Add story that will be evicted from window
        story = Story(
            story_id=1,
            title="To Be Evicted",
            score=100,
            comments=10,
            created_at=now - timedelta(days=8),  # Will be evicted
            snapshot_time=now,
            peak_score_velocity=500.0,
            peak_comment_velocity=100.0,
        )
        
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        # Evicted story should result in 0 benchmark
        score_bench, comment_bench, count = comparator.compute_benchmarks({1: story})
        
        assert score_bench == 0.0
        assert count == 0


class TestColdStart:
    """Tests for cold start behavior."""
    
    def test_day_1_uses_fixed_threshold(self, temp_data_dir):
        """Day 1: benchmark uses fixed threshold (score: 50/hr, comment: 10/hr)."""
        now = datetime.now(timezone.utc)

        # Single story created today
        story = Story(
            story_id=1,
            title="Day 1 Story",
            score=10,
            comments=5,
            created_at=now - timedelta(hours=12),  # Created 12 hours ago
            snapshot_time=now,
            peak_score_velocity=10.0,  # Very low
            peak_comment_velocity=2.0,
        )
        
        sm = StateManager(temp_data_dir)
        sm.save_stories({1: story})  # Save so cold start can find it
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = True
        comparator.config.cold_start.observation_days = 7
        comparator.config.cold_start.fixed_threshold = {"score_velocity": 50, "comment_velocity": 10}
        
        score_bench, comment_bench, count = comparator.compute_benchmarks({1: story})
        
        # Should use max of computed (10) and fixed (50) = 50
        assert score_bench == 50.0
        assert comment_bench == 10.0
    
    def test_day_7_still_uses_fixed_if_lower(self, temp_data_dir):
        """Day 7: still uses fixed threshold if computed benchmark is lower."""
        now = datetime.now(timezone.utc)

        # Stories created 7 days ago
        stories = {}
        for i in range(3):
            stories[1000 + i] = Story(
                story_id=1000 + i,
                title=f"Day 7 Story {i}",
                score=10,
                comments=5,
                created_at=now - timedelta(days=7),  # Exactly 7 days
                snapshot_time=now,
                peak_score_velocity=10.0,
                peak_comment_velocity=2.0,
            )
        
        sm = StateManager(temp_data_dir)
        sm.save_stories(stories)
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = True
        comparator.config.cold_start.observation_days = 7
        comparator.config.cold_start.fixed_threshold = {"score_velocity": 50, "comment_velocity": 10}
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Should use max of computed (10) and fixed (50) = 50
        assert score_bench == 50.0
    
    def test_day_8_switches_to_computed(self, temp_data_dir):
        """Day 8: switches to computed benchmark (even if lower than fixed)."""
        now = datetime.now(timezone.utc)

        # Stories created 6 days ago (within 7-day window)
        # System is 8 days old (cold start observation period over)
        stories = {}
        for i in range(3):
            stories[1000 + i] = Story(
                story_id=1000 + i,
                title=f"Day 8 Story {i}",
                score=50,
                comments=10,
                created_at=now - timedelta(days=6),  # Within 7-day window
                snapshot_time=now,
                peak_score_velocity=100.0,
                peak_comment_velocity=20.0,
            )
        
        sm = StateManager(temp_data_dir)
        sm.save_stories(stories)
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = True
        comparator.config.cold_start.observation_days = 7
        comparator.config.cold_start.fixed_threshold = {"score_velocity": 50, "comment_velocity": 10}
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Day 8+ uses computed benchmark (100) even if lower than fixed
        assert score_bench == 100.0
    
    def test_day_8_zero_benchmark_uses_fallback(self, temp_data_dir):
        """Day 8 with zero benchmark: fixed threshold used as fallback."""
        now = datetime.now(timezone.utc)

        # Story with zero peak
        story = Story(
            story_id=1,
            title="Zero Peak Story",
            score=0,
            comments=0,
            created_at=now - timedelta(days=8),
            snapshot_time=now,
            peak_score_velocity=0.0,
            peak_comment_velocity=0.0,
        )
        
        sm = StateManager(temp_data_dir)
        sm.save_stories({1: story})
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = True
        comparator.config.cold_start.observation_days = 7
        comparator.config.cold_start.fixed_threshold = {"score_velocity": 50, "comment_velocity": 10}
        
        score_bench, comment_bench, count = comparator.compute_benchmarks({1: story})
        
        # Day 8+ with 0 benchmark uses fixed as fallback
        assert score_bench == 50.0


class TestOutlierExclusion:
    """Tests for outlier exclusion from benchmarks."""
    
    def test_outliers_excluded_from_benchmark(self, temp_data_dir):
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
        
        sm = StateManager(temp_data_dir)
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = sm
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Should exclude the outlier
        assert score_bench == 100.0
        assert count == 1
