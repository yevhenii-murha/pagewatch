import asyncio

from app.core.logging import setup_logging
from app.worker.runner import run_forever

if __name__ == "__main__":
    setup_logging("worker")
    try:
        asyncio.run(run_forever())
    except KeyboardInterrupt:
        pass
