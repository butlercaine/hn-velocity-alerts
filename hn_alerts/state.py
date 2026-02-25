"""StateManager with atomic writes for persistent storage."""

import json
import os
from datetime import datetime
from pathlib import Path

from .models import Alert, Benchmark, Snapshot, Story


class StateManager:
    """Manages persistent state with atomic file operations."""
    
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.stories_file = self.data_dir / "stories.json"
        self.snapshots_file = self.data_dir / "snapshots.jsonl"
        self.benchmarks_file = self.data_dir / "benchmarks.json"
        self.alert_queue_file = self.data_dir / "alert_queue.json"
        
        # Ensure data directory exists
        self.data_dir.mkdir(parents=True, exist_ok=True)
    
    # ==================== Stories ====================
    
    def load_stories(self) -> dict[int, Story]:
        """Load stories from disk. Returns empty dict if file doesn't exist."""
        if not self.stories_file.exists():
            return {}
        
        try:
            data = json.loads(self.stories_file.read_text())
            # Convert keys to int and reconstruct Story objects
            stories = {}
            for story_id, story_data in data.items():
                story_data["created_at"] = datetime.fromisoformat(story_data["created_at"])
                story_data["snapshot_time"] = datetime.fromisoformat(story_data["snapshot_time"])
                stories[int(story_id)] = Story(**story_data)
            return stories
        except (json.JSONDecodeError, KeyError, ValueError) as e:
            # Corrupted file, return empty
            return {}
    
    def save_stories(self, stories: dict[int, Story]) -> None:
        """Save stories to disk with atomic write."""
        # Convert to JSON-serializable format
        data = {}
        for story_id, story in stories.items():
            story_dict = story.model_dump()
            # Convert datetime to ISO format strings
            story_dict["created_at"] = story.created_at.isoformat()
            story_dict["snapshot_time"] = story.snapshot_time.isoformat()
            data[str(story_id)] = story_dict
        
        json_data = json.dumps(data, indent=2)
        
        # Atomic write: .tmp then rename
        tmp_path = self.stories_file.with_suffix(".tmp")
        tmp_path.write_text(json_data)
        os.replace(str(tmp_path), str(self.stories_file))
    
    # ==================== Snapshots ====================
    
    def append_snapshot(self, snapshot: Snapshot) -> None:
        """Append a snapshot to the JSONL file with atomic write."""
        # Read existing snapshots
        existing_lines = []
        if self.snapshots_file.exists():
            try:
                existing_lines = self.snapshots_file.read_text().strip().split("\n")
                existing_lines = [line for line in existing_lines if line.strip()]
            except Exception:
                existing_lines = []
        
        # Create new snapshot line
        snapshot_data = snapshot.model_dump()
        snapshot_data["snapshot_time"] = snapshot.snapshot_time.isoformat()
        new_line = json.dumps(snapshot_data)
        
        # Append new line
        existing_lines.append(new_line)
        json_data = "\n".join(existing_lines)
        
        # Atomic write: .tmp then rename
        tmp_path = self.snapshots_file.with_suffix(".tmp")
        tmp_path.write_text(json_data)
        os.replace(str(tmp_path), str(self.snapshots_file))
    
    # ==================== Benchmarks ====================
    
    def load_benchmarks(self) -> Benchmark:
        """Load benchmarks from disk. Returns default if file doesn't exist."""
        if not self.benchmarks_file.exists():
            return Benchmark(last_updated=datetime.now())
        
        try:
            data = json.loads(self.benchmarks_file.read_text())
            data["last_updated"] = datetime.fromisoformat(data["last_updated"])
            return Benchmark(**data)
        except (json.JSONDecodeError, KeyError, ValueError):
            return Benchmark(last_updated=datetime.now())
    
    def save_benchmarks(self, benchmarks: Benchmark) -> None:
        """Save benchmarks to disk with atomic write."""
        data = benchmarks.model_dump()
        data["last_updated"] = benchmarks.last_updated.isoformat()
        json_data = json.dumps(data, indent=2)
        
        # Atomic write: .tmp then rename
        tmp_path = self.benchmarks_file.with_suffix(".tmp")
        tmp_path.write_text(json_data)
        os.replace(str(tmp_path), str(self.benchmarks_file))
    
    # ==================== Alert Queue ====================
    
    def load_alert_queue(self) -> list[Alert]:
        """Load alert queue from disk. Returns empty list if file doesn't exist."""
        if not self.alert_queue_file.exists():
            return []
        
        try:
            data = json.loads(self.alert_queue_file.read_text())
            alerts = []
            for alert_data in data:
                alert_data["triggered_at"] = datetime.fromisoformat(alert_data["triggered_at"])
                alerts.append(Alert(**alert_data))
            return alerts
        except (json.JSONDecodeError, KeyError, ValueError):
            return []
    
    def save_alert_queue(self, alerts: list[Alert]) -> None:
        """Save alert queue to disk with atomic write."""
        data = []
        for alert in alerts:
            alert_dict = alert.model_dump()
            alert_dict["triggered_at"] = alert.triggered_at.isoformat()
            data.append(alert_dict)
        
        json_data = json.dumps(data, indent=2)
        
        # Atomic write: .tmp then rename
        tmp_path = self.alert_queue_file.with_suffix(".tmp")
        tmp_path.write_text(json_data)
        os.replace(str(tmp_path), str(self.alert_queue_file))
    
    def clear_alert_queue(self) -> None:
        """Clear the alert queue with atomic write."""
        # Write empty array with atomic write
        tmp_path = self.alert_queue_file.with_suffix(".tmp")
        tmp_path.write_text("[]")
        os.replace(str(tmp_path), str(self.alert_queue_file))
