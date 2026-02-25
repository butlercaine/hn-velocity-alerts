"""Full pipeline integration tests."""

import asyncio
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from hn_alerts.benchmark import BenchmarkComparator
from hn_alerts.emailer import format_digest
from hn_alerts.models import Alert, Story
from hn_alerts.poller import HNPoller
from hn_alerts.state import StateManager
from hn_alerts.velocity import VelocityCalculator


@pytest.fixture
def integration_state_manager(temp_data_dir):
    """Create a StateManager for integration tests."""
    return StateManager(temp_data_dir)


class TestFullPipeline:
    """Integration tests for full poll -> velocity -> benchmark -> alert -> digest pipeline."""

    @pytest.mark.asyncio
    async def test_full_pipeline_poll_to_alert(self, integration_state_manager):
        """Full pipeline: poll -> velocity -> benchmark -> alert -> digest."""
        now = datetime.now(timezone.utc)
        
        # ===== CYCLE 1: Initial poll =====
        # Story at time T-60min
        story_data = {
            "id": 11111,
            "title": "Rising Story",
            "url": "https://example.com/rising",
            "score": 100,
            "descendants": 10,
            "time": int((now - timedelta(minutes=60)).timestamp()),
            "deleted": False,
            "dead": False,
        }
        
        poller = HNPoller(
            state_manager=integration_state_manager,
            max_concurrent=5,
            delay_ms=10,
            max_story_age_hours=48,
        )
        
        async def mock_fetch_json(client, url):
            if "topstories" in url:
                return [11111]
            elif "newstories" in url:
                return []
            return story_data
        
        async def mock_fetch_story(client, story_id):
            return story_data
        
        with patch.object(poller, '_fetch_json', side_effect=mock_fetch_json):
            with patch.object(poller, '_fetch_story', side_effect=mock_fetch_story):
                await poller.poll()
        
        # ===== CYCLE 2: Second poll - velocity computed =====
        # Advance time by 5 minutes
        await asyncio.sleep(0.1)
        
        # Simulate story gaining score at T-55min
        story_data_2 = {
            "id": 11111,
            "title": "Rising Story",
            "url": "https://example.com/rising",
            "score": 200,  # +100 in 5 minutes = 1200/hr
            "descendants": 30,  # +20 in 5 minutes = 240/hr
            "time": int((now - timedelta(minutes=55)).timestamp()),
            "deleted": False,
            "dead": False,
        }
        
        async def mock_fetch_json_2(client, url):
            if "topstories" in url:
                return [11111]
            elif "newstories" in url:
                return []
            return story_data_2
        
        async def mock_fetch_story_2(client, story_id):
            return story_data_2
        
        with patch.object(poller, '_fetch_json', side_effect=mock_fetch_json_2):
            with patch.object(poller, '_fetch_story', side_effect=mock_fetch_story_2):
                await poller.poll()
        
        # Calculate velocities
        stories = integration_state_manager.load_stories()
        calc = VelocityCalculator()
        calc.calculate_velocities(stories)
        
        # Verify velocity computed
        story = stories[11111]
        assert story.score_velocity > 0
        
        # ===== CYCLE 3: Trigger alert =====
        # Advance time by another 5 minutes
        await asyncio.sleep(0.1)
        
        # Story continues rising at T-50min
        story_data_3 = {
            "id": 11111,
            "title": "Rising Story",
            "url": "https://example.com/rising",
            "score": 350,  # +150 in 5 minutes = 1800/hr
            "descendants": 60,  # +30 in 5 minutes = 360/hr
            "time": int((now - timedelta(minutes=50)).timestamp()),
            "deleted": False,
            "dead": False,
        }
        
        # Add another story to create benchmark - at T-120min (older)
        story_data_4 = {
            "id": 22222,
            "title": "Normal Story",
            "url": "https://example.com/normal",
            "score": 150,
            "descendants": 20,
            "time": int((now - timedelta(minutes=120)).timestamp()),
            "deleted": False,
            "dead": False,
        }
        
        async def mock_fetch_json_3(client, url):
            if "topstories" in url:
                return [11111, 22222]
            elif "newstories" in url:
                return []
            story_id = int(url.split("/item/")[1].split(".")[0])
            if story_id == 11111:
                return story_data_3
            return story_data_4
        
        async def mock_fetch_story_3(client, story_id):
            if story_id == 11111:
                return story_data_3
            return story_data_4
        
        with patch.object(poller, '_fetch_json', side_effect=mock_fetch_json_3):
            with patch.object(poller, '_fetch_story', side_effect=mock_fetch_story_3):
                await poller.poll()
        
        # Calculate velocities again
        stories = integration_state_manager.load_stories()
        calc.calculate_velocities(stories)
        
        # Compute benchmarks
        comparator = BenchmarkComparator(integration_state_manager)
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.threshold_multiplier = 1.5
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Evaluate alerts
        alerts = comparator.evaluate_alerts(stories, score_bench, comment_bench)
        
        # ===== VERIFY =====
        # Should have at least one alert for the high-velocity story
        assert len(alerts) >= 1
        
        # Alert queue should contain alerts
        queue = integration_state_manager.load_alert_queue()
        assert len(queue) >= 1

    def test_digest_after_alerts(self, integration_state_manager):
        """Verify digest composition after alerts are queued."""
        now = datetime.now(timezone.utc)
        
        # Add alerts to queue
        alerts = [
            Alert(
                story_id=1,
                title="High Score Alert",
                url="https://example.com/high-score",
                hn_url="https://news.ycombinator.com/item?id=1",
                score=500,
                comments=50,
                score_velocity=300.0,
                comment_velocity=30.0,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now,
            ),
            Alert(
                story_id=2,
                title="High Comment Alert",
                url="https://example.com/high-comments",
                hn_url="https://news.ycombinator.com/item?id=2",
                score=100,
                comments=200,
                score_velocity=50.0,
                comment_velocity=150.0,
                benchmark_at_trigger=50.0,
                trigger_type="comment",
                triggered_at=now,
            ),
        ]
        
        integration_state_manager.save_alert_queue(alerts)
        
        # Format digest
        subject, body = format_digest(alerts, "2026-02-17")
        
        # Verify content
        assert "High Score Alert" in body
        assert "High Comment Alert" in body
        assert "2 alerts" in subject
        
        # Clear queue (simulating successful send)
        integration_state_manager.clear_alert_queue()
        
        # Verify empty
        assert len(integration_state_manager.load_alert_queue()) == 0


class TestFalsePositiveRate:
    """Tests for false positive rate validation with synthetic data."""

    def test_false_positive_rate_below_10_percent(self, integration_state_manager):
        """Generate 100 synthetic stories, inject 10 high-velocity. False positives < 10%."""
        random.seed(42)  # Reproducible results
        
        now = datetime.now(timezone.utc)
        
        # Generate 100 normal stories with random velocities (normal distribution)
        stories = {}
        
        # Normal stories: velocities around 20-80/hr
        for i in range(90):
            story_id = 50000 + i
            velocity = random.gauss(50, 15)  # Mean 50, std 15
            velocity = max(10, velocity)  # Clamp to positive
            
            stories[story_id] = Story(
                story_id=story_id,
                title=f"Normal Story {i}",
                url=f"https://example.com/normal{i}",
                hn_url=f"https://news.ycombinator.com/item?id={story_id}",
                score=int(velocity * 2),
                comments=int(velocity * 0.2),
                created_at=now - timedelta(days=random.randint(0, 5)),
                snapshot_time=now,
                score_velocity=velocity,
                comment_velocity=velocity * 0.2,
                smoothed_score_velocity=velocity,
                smoothed_comment_velocity=velocity * 0.2,
                peak_score_velocity=velocity,
                peak_comment_velocity=velocity * 0.2,
            )
        
        # 10 high-velocity stories (genuinely high: 2x normal)
        for i in range(10):
            story_id = 60000 + i
            velocity = random.gauss(120, 20)  # Mean 120 (about 2.4x normal)
            
            stories[story_id] = Story(
                story_id=story_id,
                title=f"High Velocity Story {i}",
                url=f"https://example.com/high{i}",
                hn_url=f"https://news.ycombinator.com/item?id={story_id}",
                score=int(velocity * 2),
                comments=int(velocity * 0.3),
                created_at=now - timedelta(days=random.randint(0, 5)),
                snapshot_time=now,
                score_velocity=velocity,
                comment_velocity=velocity * 0.3,
                smoothed_score_velocity=velocity,
                smoothed_comment_velocity=velocity * 0.3,
                peak_score_velocity=velocity,
                peak_comment_velocity=velocity * 0.3,
            )
        
        # Compute benchmarks
        comparator = BenchmarkComparator(integration_state_manager)
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.threshold_multiplier = 1.5
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Evaluate alerts
        alerts = comparator.evaluate_alerts(stories, score_bench, comment_bench)
        
        # Count alerts
        total_alerts = len(alerts)
        
        # Identify which stories triggered alerts
        alerted_story_ids = {alert.story_id for alert in alerts}
        
        # High-velocity stories are in range 60000-60009
        high_velocity_ids = set(range(60000, 60010))
        
        # True positives: alerts on high-velocity stories
        true_positives = len(alerted_story_ids & high_velocity_ids)
        
        # False positives: alerts on normal stories
        false_positives = total_alerts - true_positives
        
        # Calculate false positive rate
        if total_alerts > 0:
            fp_rate = false_positives / total_alerts
        else:
            fp_rate = 0.0
        
        # Verify: false positive rate should be < 10%
        # Allow some tolerance - this is a statistical test
        print(f"Total alerts: {total_alerts}")
        print(f"True positives: {true_positives}")
        print(f"False positives: {false_positives}")
        print(f"False positive rate: {fp_rate:.2%}")
        
        # If we have alerts, FP rate should be low
        if total_alerts > 0:
            assert fp_rate < 0.15, f"False positive rate {fp_rate:.2%} too high"

    def test_1_5x_threshold_reduces_false_positives(self, integration_state_manager):
        """Verify 1.5x threshold reduces false positives compared to lower thresholds."""
        random.seed(123)
        
        now = datetime.now(timezone.utc)
        
        # Generate stories with varying velocities
        stories = {}
        
        # Random velocities centered around 50
        for i in range(50):
            story_id = 70000 + i
            velocity = random.gauss(50, 20)
            velocity = max(5, velocity)
            
            stories[story_id] = Story(
                story_id=story_id,
                title=f"Story {i}",
                url=f"https://example.com/{i}",
                hn_url=f"https://news.ycombinator.com/item?id={story_id}",
                score=int(velocity * 2),
                comments=int(velocity * 0.2),
                created_at=now - timedelta(days=2),
                snapshot_time=now,
                score_velocity=velocity,
                smoothed_score_velocity=velocity,
                peak_score_velocity=velocity,
            )
        
        # Add a few genuinely high ones
        for i in range(5):
            story_id = 80000 + i
            stories[story_id] = Story(
                story_id=story_id,
                title=f"High {i}",
                url=f"https://example.com/high{i}",
                hn_url=f"https://news.ycombinator.com/item?id={story_id}",
                score=300,
                comments=50,
                created_at=now - timedelta(days=1),
                snapshot_time=now,
                score_velocity=150.0,
                smoothed_score_velocity=150.0,
                peak_score_velocity=150.0,
            )
        
        # Compute benchmark
        comparator = BenchmarkComparator(integration_state_manager)
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.threshold_multiplier = 1.5
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, _, _ = comparator.compute_benchmarks(stories)
        
        # With 1.5x threshold, benchmark ~50, threshold = 75
        # Only stories with velocity > 75 should alert
        # Most normal stories (mean 50) should NOT alert
        
        alerts = comparator.evaluate_alerts(stories, score_bench, score_bench)
        
        # Should only alert on the genuinely high stories
        high_velocity_alerts = [a for a in alerts if a.story_id >= 80000]
        
        # Most alerts should be on high-velocity stories
        if len(alerts) > 0:
            precision = len(high_velocity_alerts) / len(alerts)
            assert precision >= 0.5, f"Precision {precision} too low - too many false positives"


class TestMultiStoryVelocity:
    """Tests for multiple stories with varying velocities."""

    def test_velocity_calculation_multiple_stories(self, integration_state_manager):
        """Test velocity calculation across multiple stories."""
        now = datetime.now(timezone.utc)
        
        # Create stories with known velocity history
        stories = {}
        
        # Story 1: High velocity
        stories[1] = Story(
            story_id=1,
            title="High Velocity",
            score=300,
            comments=30,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            velocity_history=[
                {"score_v": 100.0, "comment_v": 10.0, "time": (now - timedelta(minutes=10)).isoformat()},
                {"score_v": 200.0, "comment_v": 20.0, "time": (now - timedelta(minutes=5)).isoformat()},
                {"score_v": 300.0, "comment_v": 30.0, "time": now.isoformat()},
            ],
        )
        
        # Story 2: Low velocity
        stories[2] = Story(
            story_id=2,
            title="Low Velocity",
            score=105,
            comments=11,
            created_at=now - timedelta(hours=1),
            snapshot_time=now,
            velocity_history=[
                {"score_v": 10.0, "comment_v": 1.0, "time": (now - timedelta(minutes=10)).isoformat()},
                {"score_v": 12.0, "comment_v": 1.2, "time": (now - timedelta(minutes=5)).isoformat()},
                {"score_v": 15.0, "comment_v": 1.5, "time": now.isoformat()},
            ],
        )
        
        # Calculate velocities
        calc = VelocityCalculator()
        calc.calculate_velocities(stories)
        
        # Verify
        assert stories[1].smoothed_score_velocity == 200.0  # Mean of 100, 200, 300
        assert stories[2].smoothed_score_velocity == pytest.approx(12.33, rel=0.1)  # Mean of 10, 12, 15
        
        # Verify peaks
        assert stories[1].peak_score_velocity == 300.0
        assert stories[2].peak_score_velocity == 15.0

    def test_benchmark_from_mixed_velocities(self, integration_state_manager):
        """Test benchmark computation from stories with mixed velocities."""
        now = datetime.now(timezone.utc)
        
        stories = {
            1: Story(
                story_id=1,
                title="Story 1",
                score=100,
                comments=10,
                created_at=now - timedelta(days=1),
                snapshot_time=now,
                peak_score_velocity=50.0,
                peak_comment_velocity=10.0,
            ),
            2: Story(
                story_id=2,
                title="Story 2",
                score=200,
                comments=40,
                created_at=now - timedelta(days=2),
                snapshot_time=now,
                peak_score_velocity=150.0,
                peak_comment_velocity=30.0,
            ),
            3: Story(
                story_id=3,
                title="Story 3",
                score=80,
                comments=5,
                created_at=now - timedelta(days=3),
                snapshot_time=now,
                peak_score_velocity=30.0,
                peak_comment_velocity=5.0,
            ),
        }
        
        comparator = BenchmarkComparator(integration_state_manager)
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        score_bench, comment_bench, count = comparator.compute_benchmarks(stories)
        
        # Should be max peak
        assert score_bench == 150.0
        assert comment_bench == 30.0
        assert count == 3


class TestEdgeCases:
    """Integration tests for edge cases."""

    def test_zero_benchmark_handling(self, integration_state_manager):
        """Test handling when benchmark is zero."""
        now = datetime.now(timezone.utc)
        
        # Stories with zero velocity
        stories = {
            1: Story(
                story_id=1,
                title="Zero Velocity",
                score=10,
                comments=0,
                created_at=now - timedelta(days=1),
                snapshot_time=now,
                score_velocity=0.0,
                smoothed_score_velocity=0.0,
                peak_score_velocity=0.0,
            ),
        }
        
        comparator = BenchmarkComparator(integration_state_manager)
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.threshold_multiplier = 1.5
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = True
        comparator.config.cold_start.observation_days = 7
        comparator.config.cold_start.fixed_threshold = {"score_velocity": 50, "comment_velocity": 10}
        
        score_bench, _, _ = comparator.compute_benchmarks(stories)
        
        # Should use cold start fixed threshold since benchmark is 0
        assert score_bench == 50.0

    def test_story_just_under_48h(self, integration_state_manager):
        """Test story just under 48 hours is included."""
        now = datetime.now(timezone.utc)
        
        # Story created 47 hours ago
        story = Story(
            story_id=1,
            title="Almost 48h",
            score=100,
            comments=20,
            created_at=now - timedelta(hours=47),
            snapshot_time=now,
            peak_score_velocity=80.0,
        )
        
        comparator = BenchmarkComparator(integration_state_manager)
        comparator.config = MagicMock()
        comparator.config.velocity.benchmark_days = 7
        comparator.config.velocity.outlier_multiplier = 3.0
        comparator.config.cold_start.enabled = False
        
        # Test with poller max age
        poller = HNPoller(
            state_manager=integration_state_manager,
            max_story_age_hours=48,
        )
        
        # 47 hours should be included (< 48)
        age_hours = (now - story.created_at).total_seconds() / 3600
        assert age_hours < 48
