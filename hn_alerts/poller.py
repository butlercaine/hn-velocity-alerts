"""HN API Poller with async concurrency and rate limiting."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import tenacity
from tenacity import retry, stop_after_attempt, wait_exponential

from .log import get_logger
from .models import Snapshot, Story
from .state import StateManager

logger = get_logger(__name__)

HN_API_BASE = "https://hacker-news.firebaseio.com/v0"


class HNPoller:
    """HackerNews API poller with async concurrency and rate limiting."""
    
    def __init__(
        self,
        state_manager: StateManager,
        max_concurrent: int = 10,
        delay_ms: int = 100,
        max_story_age_hours: int = 48,
    ):
        self.state_manager = state_manager
        self.max_concurrent = max_concurrent
        self.delay_ms = delay_ms
        self.max_story_age_hours = max_story_age_hours
        self.semaphore = asyncio.Semaphore(max_concurrent)
    
    def _load_snapshots_for_story(self, story_id: int) -> list[dict]:
        """Load all snapshots for a specific story from the JSONL file."""
        snapshots_file = self.state_manager.snapshots_file
        if not snapshots_file.exists():
            return []
        
        try:
            lines = snapshots_file.read_text().strip().split("\n")
            story_snapshots = []
            for line in lines:
                if line.strip():
                    data = json.loads(line)
                    if data.get("story_id") == story_id:
                        data["snapshot_time"] = datetime.fromisoformat(data["snapshot_time"])
                        story_snapshots.append(data)
            return story_snapshots
        except Exception:
            return []
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    async def _fetch_json(self, client: httpx.AsyncClient, url: str) -> dict | list | None:
        """Fetch JSON from URL with retry logic."""
        response = await client.get(url)
        response.raise_for_status()
        return response.json()
    
    async def _fetch_story(self, client: httpx.AsyncClient, story_id: int) -> dict | None:
        """Fetch a single story with rate limiting."""
        async with self.semaphore:
            try:
                story_data = await self._fetch_json(
                    client, f"{HN_API_BASE}/item/{story_id}.json"
                )
                return story_data
            except Exception as e:
                logger.warning("story_fetch_failed", story_id=story_id, error=str(e))
                return None
            finally:
                await asyncio.sleep(self.delay_ms / 1000)
    
    async def poll(self) -> tuple[int, int, int, float]:
        """
        Run a full poll cycle.
        
        Returns:
            tuple of (stories_polled, new_stories, failures, duration_seconds)
        """
        start_time = datetime.now()
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            # Fetch story ID lists
            try:
                topstories = await self._fetch_json(client, f"{HN_API_BASE}/topstories.json")
                newstories = await self._fetch_json(client, f"{HN_API_BASE}/newstories.json")
            except Exception as e:
                logger.error("failed_to_fetch_story_ids", error=str(e))
                return 0, 0, 0, (datetime.now() - start_time).total_seconds()
            
            # Deduplicate
            all_ids = list(set((topstories or []) + (newstories or [])))
            logger.info("fetched_story_ids", count=len(all_ids))
            
            # Calculate cutoff time
            cutoff_time = datetime.now(timezone.utc).timestamp() - (self.max_story_age_hours * 3600)
            
            # Fetch stories concurrently
            tasks = [self._fetch_story(client, story_id) for story_id in all_ids[:500]]
            results = await asyncio.gather(*tasks)
            
            # Process stories
            stories_polled = 0
            new_stories = 0
            failures = 0
            current_stories = self.state_manager.load_stories()
            now = datetime.now(timezone.utc)
            
            for story_data in results:
                if story_data is None:
                    failures += 1
                    continue
                
                # Skip deleted/dead stories
                if story_data.get("deleted") or story_data.get("dead"):
                    continue
                
                story_id = story_data.get("id")
                if story_id is None:
                    failures += 1
                    continue
                
                # Skip stories older than max_age
                created_at_unix = story_data.get("time", 0)
                if created_at_unix < cutoff_time:
                    continue
                
                created_at = datetime.fromtimestamp(created_at_unix, tz=timezone.utc)
                
                # Extract data
                url = story_data.get("url")
                hn_url = f"https://news.ycombinator.com/item?id={story_id}"
                
                # Get comments count (descendants field)
                current_score = story_data.get("score", 0) or 0
                current_comments = story_data.get("descendants", 0) or 0
                
                # Check if new or existing
                is_new = story_id not in current_stories
                
                # Load existing snapshots to compute velocity
                existing_snapshots = self._load_snapshots_for_story(story_id)
                
                # Compute velocity if we have a previous snapshot
                score_velocity = 0.0
                comment_velocity = 0.0
                velocity_history = []
                
                if existing_snapshots:
                    prev = existing_snapshots[-1]
                    prev_time = prev["snapshot_time"]
                    prev_score = prev.get("score", 0)
                    prev_comments = prev.get("comments", 0)
                    
                    delta_time_hours = (now - prev_time).total_seconds() / 3600
                    
                    if delta_time_hours > 0:
                        score_velocity = (current_score - prev_score) / delta_time_hours
                        comment_velocity = (current_comments - prev_comments) / delta_time_hours
                        
                        # Get existing history
                        if story_id in current_stories:
                            velocity_history = current_stories[story_id].velocity_history or []
                        
                        # Add new velocity to history
                        velocity_history.append({
                            "score_v": score_velocity,
                            "comment_v": comment_velocity,
                            "time": now.isoformat(),
                            "prev_score": prev_score,
                            "prev_comments": prev_comments,
                        })
                        
                        # Keep only last 6
                        if len(velocity_history) > 6:
                            velocity_history = velocity_history[-6:]
                
                # Compute smoothed velocities
                if velocity_history:
                    score_v_list = [h["score_v"] for h in velocity_history]
                    comment_v_list = [h["comment_v"] for h in velocity_history]
                    n = len(score_v_list)
                    smoothed_score = sum(score_v_list) / n
                    smoothed_comment = sum(comment_v_list) / n
                else:
                    smoothed_score = 0.0
                    smoothed_comment = 0.0
                
                # Create/update story
                story = Story(
                    story_id=story_id,
                    title=story_data.get("title", "Untitled"),
                    url=url,
                    hn_url=hn_url,
                    score=current_score,
                    comments=current_comments,
                    created_at=created_at,
                    snapshot_time=now,
                    score_velocity=score_velocity,
                    comment_velocity=comment_velocity,
                    smoothed_score_velocity=smoothed_score,
                    smoothed_comment_velocity=smoothed_comment,
                    velocity_history=velocity_history,
                )
                
                # Preserve other fields if existing
                if story_id in current_stories:
                    existing = current_stories[story_id]
                    story.peak_score_velocity = existing.peak_score_velocity
                    story.peak_comment_velocity = existing.peak_comment_velocity
                    story.alerted_score = existing.alerted_score
                    story.alerted_comment = existing.alerted_comment
                    story.is_outlier = existing.is_outlier
                    
                    # Update peaks if smoothed is higher
                    if smoothed_score > story.peak_score_velocity:
                        story.peak_score_velocity = smoothed_score
                    if smoothed_comment > story.peak_comment_velocity:
                        story.peak_comment_velocity = smoothed_comment
                
                current_stories[story_id] = story
                
                # Create snapshot
                snapshot = Snapshot(
                    story_id=story_id,
                    score=current_score,
                    comments=current_comments,
                    snapshot_time=now,
                )
                self.state_manager.append_snapshot(snapshot)
                
                stories_polled += 1
                if is_new:
                    new_stories += 1
            
            # Save stories
            self.state_manager.save_stories(current_stories)
            
            # Evict old stories (>48 hours)
            for story_id in list(current_stories.keys()):
                story = current_stories[story_id]
                age_hours = (now - story.created_at).total_seconds() / 3600
                if age_hours > self.max_story_age_hours:
                    del current_stories[story_id]
            self.state_manager.save_stories(current_stories)
        
        duration = (datetime.now() - start_time).total_seconds()
        
        logger.info(
            "poll_completed",
            stories_polled=stories_polled,
            new_stories=new_stories,
            failures=failures,
            duration_seconds=duration,
        )
        
        return stories_polled, new_stories, failures, duration
