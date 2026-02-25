"""Tests for alert threshold evaluation and deduplication."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hn_alerts.benchmark import BenchmarkComparator
from hn_alerts.models import Alert, Story
from hn_alerts.state import StateManager


@pytest.fixture
def alerting_state_manager(temp_data_dir):
    """Create a StateManager for alerting tests."""
    return StateManager(temp_data_dir)


@pytest.fixture
def alerting_comparator(alerting_state_manager):
    """Create a BenchmarkComparator for alerting tests."""
    comparator = BenchmarkComparator(alerting_state_manager)
    comparator.config = MagicMock()
    comparator.config.velocity.threshold_multiplier = 1.5
    comparator.config.velocity.outlier_multiplier = 3.0
    return comparator


class TestAlertThreshold:
    """Tests for alert threshold evaluation."""
    
    def test_no_alert_below_1_4x(self, alerting_state_manager):
        """Velocity = 1.4x benchmark: no alert."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Below Threshold",
            score=140,
            comments=14,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=140.0,
            smoothed_comment_velocity=14.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 0
    
    def test_no_alert_at_exactly_1_5x(self, alerting_state_manager):
        """Velocity = 1.5x benchmark: no alert (threshold is strictly greater than)."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Exactly 1.5x",
            score=150,
            comments=15,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=150.0,
            smoothed_comment_velocity=15.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 0
    
    def test_alert_at_1_51x(self, alerting_state_manager):
        """Velocity = 1.51x benchmark: alert triggered."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Above 1.5x",
            score=151,
            comments=15,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=151.0,
            smoothed_comment_velocity=15.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 1
        assert alerts[0].story_id == 1
    
    def test_alert_at_3x(self, alerting_state_manager):
        """Velocity = 3x benchmark: alert triggered."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="3x Alert",
            score=300,
            comments=30,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=300.0,
            smoothed_comment_velocity=30.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 1
        assert alerts[0].trigger_type == "score"


class TestDeduplication:
    """Tests for alert deduplication."""
    
    def test_first_alert_triggers_and_marks(self, alerting_state_manager):
        """Story triggers score alert: alerted_score = True, appears in queue."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="First Alert",
            score=200,
            comments=20,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=200.0,
            smoothed_comment_velocity=20.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 1
        assert story.alerted_score is True
        
        # Check it's in the queue
        queue = alerting_state_manager.load_alert_queue()
        assert len(queue) == 1
    
    def test_same_story_no_duplicate(self, alerting_state_manager):
        """Same story polled again with same velocity: no duplicate alert."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Duplicate Test",
            score=200,
            comments=20,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=200.0,
            smoothed_comment_velocity=20.0,
            alerted_score=True,  # Already alerted
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        # No new alerts since already alerted
        assert len(alerts) == 0
    
    def test_same_story_different_trigger_type(self, alerting_state_manager):
        """Same story later triggers comment alert: second alert with trigger_type = "comment"."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Both Types",
            score=200,
            comments=300,  # High comment velocity
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=150.0,  # Already alerted on score (exactly at threshold, not above)
            smoothed_comment_velocity=160.0,  # New comment alert (exceeds 1.5 * 100 = 150)
            alerted_score=True,  # Already alerted on score
            alerted_comment=False,
        )
        
        score_benchmark = 100.0
        comment_benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, score_benchmark, comment_benchmark)
        
        assert len(alerts) == 1
        assert alerts[0].trigger_type == "comment"
    
    def test_both_flags_true_no_more_alerts(self, alerting_state_manager):
        """Story with both flags true: no further alerts possible."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Fully Alerted",
            score=500,
            comments=500,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=500.0,
            smoothed_comment_velocity=500.0,
            alerted_score=True,
            alerted_comment=True,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 0


class TestAlertContent:
    """Tests for alert content fields."""
    
    def test_alert_contains_story_id(self, alerting_state_manager):
        """Alert contains correct story_id."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=99999,
            title="Content Test",
            url="https://example.com/test",
            hn_url="https://news.ycombinator.com/item?id=99999",
            score=200,
            comments=20,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=200.0,
            smoothed_comment_velocity=20.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 1
        assert alerts[0].story_id == 99999
    
    def test_alert_contains_title_url(self, alerting_state_manager):
        """Alert contains title, url, hn_url."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="My Test Story",
            url="https://example.com/my-story",
            hn_url="https://news.ycombinator.com/item?id=1",
            score=200,
            comments=20,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=200.0,
            smoothed_comment_velocity=20.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 1
        assert alerts[0].title == "My Test Story"
        assert alerts[0].url == "https://example.com/my-story"
        assert alerts[0].hn_url == "https://news.ycombinator.com/item?id=1"
    
    def test_alert_contains_velocity_and_benchmark(self, alerting_state_manager):
        """Alert contains velocity and benchmark at time of trigger."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Velocity Test",
            score=300,
            comments=30,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=300.0,
            smoothed_comment_velocity=30.0,
        )
        
        score_benchmark = 150.0
        comment_benchmark = 20.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, score_benchmark, comment_benchmark)
        
        assert len(alerts) == 1
        assert alerts[0].score_velocity == 300.0
        assert alerts[0].benchmark_at_trigger == 150.0
    
    def test_alert_trigger_type_matches(self, alerting_state_manager):
        """Alert trigger_type matches the signal that crossed threshold."""
        now = datetime.now(timezone.utc)
        
        # Score-only alert
        story = Story(
            story_id=1,
            title="Score Alert",
            score=200,
            comments=10,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=200.0,
            smoothed_comment_velocity=5.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 1
        assert alerts[0].trigger_type == "score"
    
    def test_alert_triggered_at_valid_datetime(self, alerting_state_manager):
        """Alert triggered_at is a valid datetime."""
        now = datetime.now(timezone.utc)
        
        story = Story(
            story_id=1,
            title="Time Test",
            score=200,
            comments=20,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=200.0,
            smoothed_comment_velocity=20.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: story}, benchmark, benchmark)
        
        assert len(alerts) == 1
        assert alerts[0].triggered_at is not None


class TestAlertQueue:
    """Tests for alert queue management."""
    
    def test_alerts_saved_to_queue(self, alerting_state_manager):
        """Alerts are saved to the alert queue."""
        now = datetime.now(timezone.utc)

        stories = {
            1: Story(
                story_id=1,
                title="Queue Test 1",
                score=200,
                comments=20,
                created_at=now - timedelta(hours=1),
                snapshot_time=now,
                smoothed_score_velocity=200.0,
                smoothed_comment_velocity=20.0,
            ),
            2: Story(
                story_id=2,
                title="Queue Test 2",
                score=300,
                comments=30,
                created_at=now - timedelta(hours=1),
                snapshot_time=now,
                smoothed_score_velocity=300.0,
                smoothed_comment_velocity=30.0,
            ),
        }

        benchmark = 100.0

        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5

        alerts = comparator.evaluate_alerts(stories, benchmark, benchmark)

        # Check it's in the queue
        queue = alerting_state_manager.load_alert_queue()
        assert len(queue) == 2
    
    def test_existing_alerts_preserved(self, alerting_state_manager):
        """Existing alerts in queue are preserved when new alerts added."""
        now = datetime.now(timezone.utc)

        # Pre-existing alert
        existing_alert = Alert(
            story_id=999,
            title="Existing Alert",
            url="https://example.com/existing",
            hn_url="https://news.ycombinator.com/item?id=999",
            score=500,
            comments=100,
            score_velocity=500.0,
            comment_velocity=100.0,
            benchmark_at_trigger=100.0,
            trigger_type="score",
            triggered_at=now - timedelta(hours=2),
        )

        alerting_state_manager.save_alert_queue([existing_alert])
        
        # Now add new alert
        new_story = Story(
            story_id=1,
            title="New Alert",
            score=200,
            comments=20,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            smoothed_score_velocity=200.0,
            smoothed_comment_velocity=20.0,
        )
        
        benchmark = 100.0
        
        comparator = BenchmarkComparator.__new__(BenchmarkComparator)
        comparator.state_manager = alerting_state_manager
        comparator.config = MagicMock()
        comparator.config.velocity.threshold_multiplier = 1.5
        
        alerts = comparator.evaluate_alerts({1: new_story}, benchmark, benchmark)
        
        # Check queue has both
        queue = alerting_state_manager.load_alert_queue()
        assert len(queue) == 2
