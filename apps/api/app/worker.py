import redis
from rq import Worker

from app.core.config import get_settings


def run_worker() -> None:
    settings = get_settings()
    conn = redis.from_url(settings.REDIS_URL)
    worker = Worker(["gst_recon"], connection=conn)
    worker.work()


if __name__ == "__main__":
    run_worker()
