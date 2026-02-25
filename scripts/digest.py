#!/usr/bin/env python3
"""Digest entry point for HN Velocity Alerts.

Sends email digest of queued alerts.
"""

import logging
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from hn_alerts.config import load_config, get_config
from hn_alerts.emailer import run_digest
from hn_alerts.state import StateManager


def main():
    """Run the digest emailer."""
    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s"
    )
    logger = logging.getLogger(__name__)
    
    logger.info("Starting HN Velocity Alerts digest")
    
    # Load config
    config_path = project_root / "config.yaml"
    config = load_config(config_path)
    
    # Setup paths
    data_dir = Path(config.paths.data_dir)
    state_manager = StateManager(data_dir)
    
    # Run digest
    success = run_digest(config, state_manager, logger)
    
    if success:
        logger.info("Digest completed successfully")
        return 0
    else:
        logger.error("Digest failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
