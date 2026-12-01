import uuid

from datetime import datetime

from redis import Redis
from rq import Queue
from rq import Retry
from rq.registry import ScheduledJobRegistry
from app.config import config

JOB_TIMEOUT_SECONDS = 30
JOB_RETRY = Retry(max=2, interval=[1, 2])

DRAFT_EMAIL_JOB = "app.jobs.process_email.process_email"
DRAFT_EMAIL_TIMEOUT_SECONDS = 300

GMAIL_WATCH_JOB = "app.jobs.mailbox_watch.start_gmail_watch"
OUTLOOK_SUBSCRIPTION_JOB = "app.jobs.mailbox_watch.start_outlook_subscription"

redis_connection = Redis.from_url(config.REDIS_URL)

sync_queue = Queue(config.REDIS_SYNC_QUEUE, connection=redis_connection)
draft_queue = Queue(config.REDIS_DRAFT_QUEUE, connection=redis_connection)

def get_sync_queue() -> Queue:
    return sync_queue

def enqueue_new_gmail(job_name:str, queue: Queue, account_id: uuid.UUID, history_id: int) -> str:
    job = queue.enqueue(job_name, str(account_id), history_id, job_timeout=JOB_TIMEOUT_SECONDS, retry=JOB_RETRY)
    return job.id

def enqueue_new_outlook(job_name: str, queue: Queue, account_id: uuid.UUID, message_id: str) -> str:
    job = queue.enqueue(job_name, str(account_id), message_id, job_timeout=JOB_TIMEOUT_SECONDS, retry=JOB_RETRY)
    return job.id

def enqueue_draft_email(queue: Queue, email_id: uuid.UUID) -> str:
    job = queue.enqueue(DRAFT_EMAIL_JOB, str(email_id), job_id=f"draft-email-{email_id}", job_timeout=DRAFT_EMAIL_TIMEOUT_SECONDS)
    return job.id

def enqueue_gmail_watch(queue: Queue, account_id: uuid.UUID, at: datetime | None = None) -> str:
    return _enqueue_mailbox_watch(queue, GMAIL_WATCH_JOB, "gmail-watch", account_id, at)

def enqueue_outlook_subscription(queue: Queue, account_id: uuid.UUID, at: datetime | None = None) -> str:
    return _enqueue_mailbox_watch(queue, OUTLOOK_SUBSCRIPTION_JOB, "outlook-subscription", account_id, at)

def _enqueue_mailbox_watch(queue: Queue, job_name: str, prefix: str, account_id: uuid.UUID, at: datetime | None) -> str:
    # Run now, or schedule the renewal for `at`. Each account keeps at most one pending
    # renewal: scheduling one removes any other already scheduled for that account (e.g.
    # from an earlier manual start), so re-running a start never leaves two chains.
    if at is None:
        return queue.enqueue(job_name, str(account_id), job_timeout=JOB_TIMEOUT_SECONDS, retry=JOB_RETRY).id

    account_prefix = f"{prefix}-{account_id}-"
    job_id = f"{account_prefix}{int(at.timestamp())}"
    registry = ScheduledJobRegistry(queue=queue)
    for scheduled_id in registry.get_job_ids():
        if scheduled_id.startswith(account_prefix) and scheduled_id != job_id:
            registry.remove(scheduled_id, delete_job=True)

    return queue.enqueue_at(at, job_name, str(account_id), job_id=job_id, job_timeout=JOB_TIMEOUT_SECONDS, retry=JOB_RETRY).id
