import asyncio
import logging
import sys

from app.bot.runner import main
from app.core.logging import setup_logging

if __name__ == "__main__":
    setup_logging("bot")
    try:
        exit_code = asyncio.run(main())
    except KeyboardInterrupt:
        logging.getLogger("pagewatch.bot").info("bot stopped")
        exit_code = 0
    sys.exit(exit_code)
