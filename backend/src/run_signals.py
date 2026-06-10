#!/usr/bin/env python3
"""Entry point for signal detection cron."""
import sys
from signals import run_signals

dry_run = "--dry-run" in sys.argv
no_linkedin = "--no-linkedin" in sys.argv
no_news = "--no-news" in sys.argv

stats = run_signals(
    check_linkedin_enabled=not no_linkedin,
    check_news_enabled=not no_news,
    dry_run=dry_run,
)
sys.exit(1 if stats["errors"] > 0 else 0)
