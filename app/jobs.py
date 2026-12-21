"""The DB owns jobs. Redis only transports short wakeups to a dedicated worker."""
import logging
import os
import time
from functools import lru_cache
from threading import Event, Thread

from celery import Celery

from .review import LocalReviewer, Worker
from .store import configured_store

queue = Celery("hypothesislab", broker=os.getenv("HYPOTHESISLAB_BROKER", "redis://127.0.0.1:6379/0"))
queue.conf.update(task_ignore_result=True, task_acks_late=True, task_reject_on_worker_lost=True,
                  task_serializer="json", accept_content=["json"], worker_prefetch_multiplier=1,
                  broker_connection_retry_on_startup=True, task_publish_retry=False,
                  broker_transport_options={"max_retries": 1, "socket_connect_timeout": 2,
                                            "socket_timeout": 3, "visibility_timeout": 420})


@lru_cache(maxsize=1)
def worker():
    store = configured_store()
    store.initialize()
    return Worker(store, LocalReviewer())


@queue.task(name="hl.review")
def execute_review():
    runner = worker()
    item = runner.claim()
    if item:
        runner.handle(item)


class Dispatcher:
    def __init__(self, store):
        self.store = store
        self.stop = Event()
        self.wakeup = Event()
        self.thread = Thread(target=self.run, daemon=True, name="hl-dispatch")

    def run(self):
        while not self.stop.is_set():
            try:
                with self.store.connect() as db:
                    pending = db.execute(
                        "SELECT 1 FROM steps WHERE status='queued' OR (status='running' AND lease<?) LIMIT 8",
                        (int(time.time()),)).fetchall()
                for _ in pending:
                    if self.stop.is_set():
                        return
                    execute_review.apply_async(expires=12, retry=False)
            except Exception:
                logging.warning("Review queue unavailable. Pending steps remain in database.")
            self.wakeup.wait(10)
            self.wakeup.clear()


@queue.task(name="hl.index")
def index_project(project_id):
    from .indexing import prepare
    from .vector_rag import VectorRAG
    prepare(worker().store, VectorRAG(), project_id)
