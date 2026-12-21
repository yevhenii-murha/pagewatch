import asyncio
import logging
import sys

from app.bot.runner import main

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)

if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
    except KeyboardInterrupt:
        logging.getLogger("pagewatch.bot").info("bot stopped")
        exit_code = 0
    sys.exit(exit_code)
