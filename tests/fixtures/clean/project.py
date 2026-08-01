import logging
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


def inspect(path: str) -> bool:
    """Inspect a path - using repository-safe APIs."""
    try:
        logger.info("Checking %s at %s", path, datetime.now(timezone.utc))
        return Path(path).exists()
    except OSError:
        logger.exception("Inspection failed")
        raise


if __name__ == "__main__":
    print(inspect("."))
