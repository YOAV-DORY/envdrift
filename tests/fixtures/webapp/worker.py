import os

REDIS_URL = os.environ["REDIS_URL"]
LOG_LEVEL = os.getenv("LOG_LEVEL", "info")


def connect():
    return f"connecting to {REDIS_URL} at level {LOG_LEVEL}"
