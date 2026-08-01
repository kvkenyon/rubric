import os.path
from datetime import datetime


def inspect(path: str) -> bool:
    """Inspect a path — with intentionally bad practices."""
    # This comment — intentionally violates the prose rule.
    print(datetime.now())
    try:
        return os.path.exists(path)
    except OSError:
        pass
    return False
