"""Job queue: RQ on Render Key Value, or inline (tests and local runs without Redis).

Enqueue only after the request transaction commits, so the worker sees the rows.
"""

from typing import Any

from app.config import get_settings


def enqueue(task: str, **kwargs: Any) -> None:
    if get_settings().job_mode == "inline":
        from app.jobs import tasks

        getattr(tasks, task)(**kwargs)
        return
    from redis import Redis
    from rq import Queue

    q = Queue("default", connection=Redis.from_url(get_settings().redis_url))
    q.enqueue(f"app.jobs.tasks.{task}", kwargs=kwargs, job_timeout=600)
