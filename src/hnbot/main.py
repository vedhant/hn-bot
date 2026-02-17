from __future__ import annotations

import argparse
import asyncio
import logging

from hnbot.config import load_settings
from hnbot.discord_bot import run_bot
from hnbot.logging_setup import setup_logging
from hnbot.state import ensure_state_layout


def main() -> None:
    parser = argparse.ArgumentParser(description="hnbot")
    parser.add_argument(
        "--bootstrap-only",
        action="store_true",
        help="Initialize state files and exit",
    )
    args = parser.parse_args()

    settings = load_settings()
    state_paths = ensure_state_layout(settings.data_dir)
    setup_logging(settings.log_level, state_paths)
    logger = logging.getLogger("hnbot.main")
    logger.info("Bootstrap complete")
    logger.info("Runtime config: provider=%s style=%s", settings.provider, settings.style)
    logger.info("State directory: %s", state_paths.root)

    if args.bootstrap_only:
        logger.info("Exiting due to --bootstrap-only")
        return

    logger.info("Starting Discord bot process")
    asyncio.run(run_bot(settings, state_paths))


if __name__ == "__main__":
    main()
