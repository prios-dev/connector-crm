#!/usr/bin/env python3
"""Entry point for Via AI sync cron."""
import sys
from pathlib import Path

try:
    import dotenv
    dotenv.load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass  # dotenv optional; env vars may already be set

from sync import run_sync

dry_run = "--dry-run" in sys.argv
stats = run_sync(dry_run=dry_run)
sys.exit(1 if stats["errors"] > 0 else 0)
