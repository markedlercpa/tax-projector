"""RQ worker entry point, plus the nightly QBO refresh schedule.

The nightly refresh is enqueued once per UTC day at NIGHTLY_REFRESH_HOUR_UTC (default 7).
A Redis key makes it run once per day even with more than one worker. Run it on demand with
``python worker.py refresh-now``.
"""

import logging
import os
import sys
import threading
import time
from datetime import UTC, datetime

from redis import Redis
from rq import Queue, Worker

from app.config import get_settings

log = logging.getLogger("worker")
logging.basicConfig(level=logging.INFO)


def _scheduler(conn: Redis) -> None:
    hour = int(os.environ.get("NIGHTLY_REFRESH_HOUR_UTC", "7"))
    q = Queue("default", connection=conn)
    while True:
        now = datetime.now(UTC)
        if now.hour == hour:
            key = f"nightly-refresh:{now.date().isoformat()}"
            if conn.set(key, "1", nx=True, ex=2 * 86400):
                q.enqueue("app.jobs.tasks.refresh_all", job_timeout=1800)
                log.info("nightly refresh enqueued")
        time.sleep(60)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "refresh-now":
        from app.jobs.tasks import refresh_all

        print(refresh_all())
        return
    conn = Redis.from_url(get_settings().redis_url)
    threading.Thread(target=_scheduler, args=(conn,), daemon=True).start()
    Worker([Queue("default", connection=conn)], connection=conn).work()


if __name__ == "__main__":
    main()
