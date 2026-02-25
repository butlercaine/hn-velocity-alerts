"""Velocity calculator with rolling averages and peak tracking."""

from datetime import datetime, timezone

from .log import get_logger
from .models import Story

logger = get_logger(__name__)


class VelocityCalculator:
    """Calculate story velocities with smoothing and peak tracking."""
    
    def __init__(self, smoothing_window: int = 6):
        self.smoothing_window = smoothing_window
    
    def calculate_velocities(self, stories: dict[int, Story]) -> int:
        """
        Calculate velocities for all stories with >= 2 snapshots.
        
        Returns:
            Number of stories with velocity computed
        """
        velocities_computed = 0
        
        for story_id, story in stories.items():
            # Need at least 2 data points in velocity history
            if len(story.velocity_history) < 1:
                continue
            
            # Get previous velocity data
            if len(story.velocity_history) == 0:
                continue
            
            # Get the last entry for comparison
            last_entry = story.velocity_history[-1]
            
            # Calculate instantaneous velocity using the last delta
            # We need the previous score/comments to calculate this
            # But we don't have previous snapshot data in velocity_history
            # So we'll compute from current vs previous velocity history
            
            # Actually, let's recalculate: we need delta between current and previous
            # The velocity_history stores the deltas computed at each snapshot
            
            # For now, let's assume velocity was computed when we added to history
            # Extract velocities from history
            score_velocities = [h["score_v"] for h in story.velocity_history]
            comment_velocities = [h["comment_v"] for h in story.velocity_history]
            
            if not score_velocities:
                continue
            
            # Current instantaneous velocity is the last one
            story.score_velocity = score_velocities[-1]
            story.comment_velocity = comment_velocities[-1]
            
            # Smoothed velocity = rolling average of last N points
            n = min(self.smoothing_window, len(score_velocities))
            story.smoothed_score_velocity = sum(score_velocities[-n:]) / n
            story.smoothed_comment_velocity = sum(comment_velocities[-n:]) / n
            
            # Peak tracking - track max of raw velocities
            max_score_v = max(score_velocities) if score_velocities else 0
            max_comment_v = max(comment_velocities) if comment_velocities else 0
            if max_score_v > story.peak_score_velocity:
                story.peak_score_velocity = max_score_v
            if max_comment_v > story.peak_comment_velocity:
                story.peak_comment_velocity = max_comment_v
            
            velocities_computed += 1
        
        logger.info("velocities_computed", count=velocities_computed)
        return velocities_computed
    
    def compute_and_store_velocity(
        self,
        current_story: Story,
        current_score: int,
        current_comments: int,
        snapshot_time: datetime,
    ) -> bool:
        """
        Compute velocity from previous snapshot and store in history.
        
        Returns:
            True if velocity was computed, False if insufficient data
        """
        # Get previous data from velocity_history or story fields
        if not current_story.velocity_history:
            # First data point - can't compute velocity yet
            # Initialize with zero velocity
            current_story.velocity_history.append({
                "score_v": 0.0,
                "comment_v": 0.0,
                "time": snapshot_time.isoformat(),
            })
            return False
        
        # Get previous snapshot data
        # We need to track previous score/comments somewhere
        # Let's use the last velocity history entry's implied values
        # Actually, we should store score and comments at each history point
        
        # For now, let's use a simpler approach:
        # If we have history, compute delta from the last stored score/comment
        # We need to track previous values - let's add them to history
        
        last_history = current_story.velocity_history[-1]
        prev_score = last_history.get("prev_score", current_score)
        prev_comments = last_history.get("prev_comments", current_comments)
        prev_time = datetime.fromisoformat(last_history["time"])
        
        # Calculate delta
        delta_time_hours = (snapshot_time - prev_time).total_seconds() / 3600
        
        if delta_time_hours <= 0:
            return False
        
        delta_score = current_score - prev_score
        delta_comments = current_comments - prev_comments
        
        # Compute instantaneous velocity
        score_velocity = delta_score / delta_time_hours
        comment_velocity = delta_comments / delta_time_hours
        
        # Store in history with current values for next iteration
        current_story.velocity_history.append({
            "score_v": score_velocity,
            "comment_v": comment_velocity,
            "time": snapshot_time.isoformat(),
            "prev_score": current_score,
            "prev_comments": current_comments,
        })
        
        # Keep only last 6 entries
        if len(current_story.velocity_history) >= self.smoothing_window:
            current_story.velocity_history = current_story.velocity_history[-self.smoothing_window:]
        
        return True
