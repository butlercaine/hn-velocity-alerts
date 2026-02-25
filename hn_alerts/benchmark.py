"""Benchmark comparator with 7-day rolling window and alert evaluation."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import get_config
from .log import get_logger
from .models import Alert, Benchmark, Story
from .state import StateManager

logger = get_logger(__name__)


class BenchmarkComparator:
    """Compare velocities against rolling benchmarks and trigger alerts."""
    
    def __init__(self, state_manager: StateManager):
        self.state_manager = state_manager
        self.config = get_config()
    
    def compute_benchmarks(
        self,
        stories: dict[int, Story],
    ) -> tuple[float, float, int]:
        """
        Compute score and comment benchmarks from eligible stories.
        
        Returns:
            tuple of (score_benchmark, comment_benchmark, eligible_count)
        """
        now = datetime.now(timezone.utc)
        benchmark_days = self.config.velocity.benchmark_days
        outlier_multiplier = self.config.velocity.outlier_multiplier
        
        # Find eligible stories (created within window, not outliers)
        # Stories exactly at boundary (e.g., 7 days for 7-day window) are included
        # Use epsilon for floating point boundary comparison
        EPSILON = 1e-6
        eligible = []
        for story in stories.values():
            age_seconds = (now - story.created_at).total_seconds()
            age_days = age_seconds / 86400
            if age_days <= benchmark_days + EPSILON and not story.is_outlier:
                eligible.append(story)
        
        # Compute benchmarks from peaks
        score_benchmark = 0.0
        comment_benchmark = 0.0
        
        if eligible:
            score_benchmark = max(s.peak_score_velocity for s in eligible)
            comment_benchmark = max(s.peak_comment_velocity for s in eligible)
        
        # Apply cold start logic if needed
        effective_score, effective_comment = self._apply_cold_start(
            score_benchmark, comment_benchmark, len(eligible)
        )
        
        # Save benchmarks
        benchmark = Benchmark(
            score_benchmark=effective_score,
            comment_benchmark=effective_comment,
            last_updated=now,
            stories_in_window=len(eligible),
        )
        self.state_manager.save_benchmarks(benchmark)
        
        logger.info(
            "benchmarks_computed",
            raw_score=score_benchmark,
            raw_comment=comment_benchmark,
            effective_score=effective_score,
            effective_comment=effective_comment,
            eligible_stories=len(eligible),
        )
        
        return effective_score, effective_comment, len(eligible)
    
    def _apply_cold_start(
        self,
        score_benchmark: float,
        comment_benchmark: float,
        eligible_count: int,
    ) -> tuple[float, float]:
        """Apply cold start thresholds if system is in observation period."""
        
        if not self.config.cold_start.enabled:
            return score_benchmark, comment_benchmark
        
        # Determine system age
        stories = self.state_manager.load_stories()
        
        if not stories:
            # No stories yet - use fixed thresholds
            return (
                self.config.cold_start.fixed_threshold["score_velocity"],
                self.config.cold_start.fixed_threshold["comment_velocity"],
            )
        
        # Find earliest story creation time
        earliest = min(s.created_at for s in stories.values())
        now = datetime.now(timezone.utc)
        system_age_days = (now - earliest).days
        
        if system_age_days < self.config.cold_start.observation_days:
            # Cold start mode - use max of computed and fixed
            fixed_score = self.config.cold_start.fixed_threshold["score_velocity"]
            fixed_comment = self.config.cold_start.fixed_threshold["comment_velocity"]
            
            logger.info(
                "cold_start_active",
                system_age_days=system_age_days,
                observation_days=self.config.cold_start.observation_days,
                fixed_score=fixed_score,
                fixed_comment=fixed_comment,
            )
            
            return (
                max(score_benchmark, fixed_score),
                max(comment_benchmark, fixed_comment),
            )
        
        # Day 8+ - use computed benchmarks, with fallback to fixed if 0
        return (
            score_benchmark or self.config.cold_start.fixed_threshold["score_velocity"],
            comment_benchmark or self.config.cold_start.fixed_threshold["comment_velocity"],
        )
    
    def evaluate_alerts(
        self,
        stories: dict[int, Story],
        score_benchmark: float,
        comment_benchmark: float,
    ) -> list[Alert]:
        """
        Evaluate alert thresholds and queue new alerts.
        
        Returns:
            List of new alerts triggered
        """
        now = datetime.now(timezone.utc)
        threshold_multiplier = self.config.velocity.threshold_multiplier
        
        score_threshold = score_benchmark * threshold_multiplier
        comment_threshold = comment_benchmark * threshold_multiplier
        
        new_alerts = []
        
        for story in stories.values():
            # Skip if already alerted on both
            if story.alerted_score and story.alerted_comment:
                continue
            
            # Check score threshold
            if (
                not story.alerted_score
                and story.smoothed_score_velocity > score_threshold
            ):
                alert = Alert(
                    story_id=story.story_id,
                    title=story.title,
                    url=story.url,
                    hn_url=story.hn_url,
                    score=story.score,
                    comments=story.comments,
                    score_velocity=story.smoothed_score_velocity,
                    comment_velocity=story.smoothed_comment_velocity,
                    benchmark_at_trigger=score_benchmark,
                    trigger_type="score",
                    triggered_at=now,
                )
                new_alerts.append(alert)
                story.alerted_score = True
                logger.info(
                    "alert_triggered",
                    story_id=story.story_id,
                    trigger_type="score",
                    velocity=story.smoothed_score_velocity,
                    threshold=score_threshold,
                )
            
            # Check comment threshold
            if (
                not story.alerted_comment
                and story.smoothed_comment_velocity > comment_threshold
            ):
                alert = Alert(
                    story_id=story.story_id,
                    title=story.title,
                    url=story.url,
                    hn_url=story.hn_url,
                    score=story.score,
                    comments=story.comments,
                    score_velocity=story.smoothed_score_velocity,
                    comment_velocity=story.smoothed_comment_velocity,
                    benchmark_at_trigger=comment_benchmark,
                    trigger_type="comment",
                    triggered_at=now,
                )
                new_alerts.append(alert)
                story.alerted_comment = True
                logger.info(
                    "alert_triggered",
                    story_id=story.story_id,
                    trigger_type="comment",
                    velocity=story.smoothed_comment_velocity,
                    threshold=comment_threshold,
                )
        
        # Save updated stories with alert flags
        self.state_manager.save_stories(stories)
        
        # Add to alert queue (atomically)
        if new_alerts:
            existing_alerts = self.state_manager.load_alert_queue()
            all_alerts = existing_alerts + new_alerts
            self.state_manager.save_alert_queue(all_alerts)
        
        logger.info("alerts_evaluated", new_alerts=len(new_alerts))
        return new_alerts
    
    def detect_outliers(self, stories: dict[int, Story]) -> int:
        """
        Detect outliers based on velocity > 3x smoothed.
        
        Returns:
            Number of outliers detected
        """
        outlier_multiplier = self.config.velocity.outlier_multiplier
        outliers_found = 0
        
        for story in stories.values():
            if not story.velocity_history or len(story.velocity_history) < 2:
                continue
            
            # Check if current raw velocity > 3x smoothed
            if story.smoothed_score_velocity > 0:
                if story.score_velocity > outlier_multiplier * story.smoothed_score_velocity:
                    story.is_outlier = True
                    outliers_found += 1
                    logger.info(
                        "outlier_detected",
                        story_id=story.story_id,
                        velocity_type="score",
                        raw=story.score_velocity,
                        smoothed=story.smoothed_score_velocity,
                    )
            
            if story.smoothed_comment_velocity > 0:
                if story.comment_velocity > outlier_multiplier * story.smoothed_comment_velocity:
                    story.is_outlier = True
                    outliers_found += 1
                    logger.info(
                        "outlier_detected",
                        story_id=story.story_id,
                        velocity_type="comment",
                        raw=story.comment_velocity,
                        smoothed=story.smoothed_comment_velocity,
                    )
        
        logger.info("outliers_detected", count=outliers_found)
        return outliers_found
