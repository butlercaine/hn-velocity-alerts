"""Configuration loader for HN Alerts."""

import os
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass
class PollingConfig:
    interval_minutes: int = 5
    concurrent_requests: int = 10
    delay_ms: int = 100
    max_story_age_hours: int = 48


@dataclass
class VelocityConfig:
    smoothing_window: int = 6
    benchmark_days: int = 7
    threshold_multiplier: float = 1.5
    outlier_multiplier: float = 3.0


@dataclass
class ColdStartConfig:
    enabled: bool = True
    observation_days: int = 7
    fixed_threshold: dict = None
    
    def __post_init__(self):
        if self.fixed_threshold is None:
            self.fixed_threshold = {"score_velocity": 50, "comment_velocity": 10}


@dataclass
class EmailConfig:
    digest_interval_hours: int = 6
    recipient: str = ""
    smtp_host: str = ""
    smtp_port: int = 587


@dataclass
class PathsConfig:
    data_dir: str = "~/hn-alerts/data"
    log_dir: str = "~/hn-alerts/logs"


@dataclass
class Config:
    polling: PollingConfig
    velocity: VelocityConfig
    cold_start: ColdStartConfig
    email: EmailConfig
    paths: PathsConfig


def load_config(config_path: str | Path = None) -> Config:
    """Load configuration from YAML file with path expansion."""
    
    if config_path is None:
        # Default to config.yaml in the hn-alerts directory
        config_path = Path(__file__).parent.parent / "config.yaml"
    else:
        config_path = Path(config_path)
    
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    
    # Load YAML
    with open(config_path) as f:
        raw = yaml.safe_load(f)
    
    # Expand ~ in paths
    if "paths" in raw:
        for key, value in raw["paths"].items():
            if isinstance(value, str) and value.startswith("~"):
                raw["paths"][key] = os.path.expanduser(value)
    
    # Parse into dataclasses
    return Config(
        polling=PollingConfig(**raw.get("polling", {})),
        velocity=VelocityConfig(**raw.get("velocity", {})),
        cold_start=ColdStartConfig(**raw.get("cold_start", {})),
        email=EmailConfig(**raw.get("email", {})),
        paths=PathsConfig(**raw.get("paths", {})),
    )


# Default config instance
_default_config: Config | None = None


def get_config(config_path: str | Path = None) -> Config:
    """Get or create the default config instance."""
    global _default_config
    if _default_config is None:
        _default_config = load_config(config_path)
    return _default_config
