"""Keep provider push notifications alive for connected mailboxes.

Gmail: users.watch publishes new-mail events to GMAIL_PUBSUB_TOPIC (lasts 7 days).
Outlook: a Graph subscription posts to OUTLOOK_NOTIFICATION_URL (lasts under 3 days).

Each job is queued when an account connects. After it starts or renews the watch, it
schedules itself again a day before the watch expires. The chain ends when the account is
disconnected (the job finds it deleted and stops), and disconnecting also calls
stop_mailbox_watch so the provider stops sending right away.

To start watches for accounts connected before this existed:

    docker compose exec api python -m app.jobs.mailbox_watch
"""
import logging
import sys
import uuid

from datetime import datetime
from datetime import timedelta
from datetime import timezone

import requests

from app.auth import outlook_pubsub_token
from app.config import config
from app.db.schema import EmailAccount
from app.db.schema import EmailServiceProvider
from app.db.session import SessionLocal
from app.email_service.gmail.gmail import GmailService
from app.email_service.gmail.token_manager import GmailTokenManager
from app.email_service.gmail.types.watch import WatchRequest
from app.email_service.outlook.outlook import OutlookService
from app.email_service.outlook.token_manager import OutlookTokenManager
from app.email_service.outlook.types.error import OutlookServiceError
from app.email_service.outlook.types.subscription import SubscriptionCreateRequest
from app.email_service.outlook.types.subscription import SubscriptionRenewRequest
from app.email_service.types.error import EmailServiceError
from app.queue.redis import enqueue_gmail_watch
from app.queue.redis import enqueue_outlook_subscription
from app.queue.redis import sync_queue
from app.repositories.email_account import email_account_find_one_by_id

logger = logging.getLogger(__name__)

RENEW_BEFORE_EXPIRY = timedelta(days=1)
MIN_RENEW_DELAY = timedelta(hours=1)
GMAIL_DEFAULT_LIFETIME = timedelta(days=7)


def start_gmail_watch(account_id: str) -> None:
    if not config.GMAIL_PUBSUB_TOPIC:
        logger.warning("GMAIL_PUBSUB_TOPIC is not set; not watching Gmail", extra={"account_id": account_id})
        return

    with SessionLocal() as db:
        account = _active_account(db, uuid.UUID(account_id), EmailServiceProvider.gmail)
        if account is None:
            return

        response = GmailService(GmailTokenManager(account)).watch(WatchRequest(topicName=config.GMAIL_PUBSUB_TOPIC))

        # Only the first watch sets the starting point. Without it the first notification
        # falls back to syncing the 25 most recent inbox emails. A renewal keeps the
        # stored id so mail that arrived since the last sync is still picked up.
        if account.gmail_history_id is None:
            account.gmail_history_id = response.historyId
        expires_at = response.expires_at or datetime.now(timezone.utc) + GMAIL_DEFAULT_LIFETIME
        account.gmail_watch_expires_at = expires_at
        db.commit()

    renew_at = _renew_at(expires_at)
    enqueue_gmail_watch(sync_queue, uuid.UUID(account_id), at=renew_at)
    logger.info("Gmail watch started", extra={"account_id": account_id, "expires_at": expires_at.isoformat(), "renew_at": renew_at.isoformat()})


def start_outlook_subscription(account_id: str) -> None:
    if not config.OUTLOOK_NOTIFICATION_URL:
        logger.warning("OUTLOOK_NOTIFICATION_URL is not set; not subscribing to Outlook", extra={"account_id": account_id})
        return

    with SessionLocal() as db:
        account = _active_account(db, uuid.UUID(account_id), EmailServiceProvider.outlook)
        if account is None:
            return

        outlook = OutlookService(OutlookTokenManager(account))
        subscription = None

        if account.outlook_subscription_id is not None:
            try:
                subscription = outlook.renew_subscription(SubscriptionRenewRequest(id=account.outlook_subscription_id))
            except OutlookServiceError as error:
                if error.status_code != 404:
                    raise
                logger.info("Outlook subscription is gone; creating a new one", extra={"account_id": account_id})

        if subscription is None:
            # Graph calls the notification URL to validate it before this returns.
            subscription = outlook.post_subscription(SubscriptionCreateRequest(
                notificationUrl=config.OUTLOOK_NOTIFICATION_URL,
                clientState=outlook_pubsub_token.encode(account.id),
            ))

        expires_at = _aware(subscription.expirationDateTime)
        account.outlook_subscription_id = subscription.id
        account.outlook_subscription_expires_at = expires_at
        db.commit()

    renew_at = _renew_at(expires_at)
    enqueue_outlook_subscription(sync_queue, uuid.UUID(account_id), at=renew_at)
    logger.info("Outlook subscription active", extra={"account_id": account_id, "expires_at": expires_at.isoformat(), "renew_at": renew_at.isoformat()})


def stop_mailbox_watch(account: EmailAccount) -> None:
    """Tell the provider to stop sending notifications. Best effort, and must run before
    the account's tokens are removed. A failure is logged, never raised: the webhooks
    already ignore disconnected accounts, and the watch or subscription expires anyway."""
    try:
        if account.provider == EmailServiceProvider.gmail:
            GmailService(GmailTokenManager(account)).stop()
            account.gmail_watch_expires_at = None
        elif account.provider == EmailServiceProvider.outlook and account.outlook_subscription_id is not None:
            OutlookService(OutlookTokenManager(account)).delete_subscription(account.outlook_subscription_id)
            account.outlook_subscription_id = None
            account.outlook_subscription_expires_at = None
    except (EmailServiceError, requests.RequestException):
        logger.exception("Could not stop mailbox notifications", extra={"account_id": str(account.id), "provider": str(account.provider)})


def _active_account(db, account_id: uuid.UUID, provider: EmailServiceProvider) -> EmailAccount | None:
    account = email_account_find_one_by_id(db, account_id)
    if account is None or account.deleted_at is not None:
        logger.info("Not watching a missing or disconnected account", extra={"account_id": str(account_id)})
        return None
    if account.provider != provider:
        logger.warning("Not watching: account is a different provider", extra={"account_id": str(account_id), "provider": str(account.provider)})
        return None
    return account


def _renew_at(expires_at: datetime) -> datetime:
    now = datetime.now(timezone.utc)
    return max(expires_at - RENEW_BEFORE_EXPIRY, now + MIN_RENEW_DELAY)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def main() -> int:
    with SessionLocal() as db:
        accounts = db.query(EmailAccount).filter(EmailAccount.deleted_at.is_(None)).all()
        for account in accounts:
            if account.provider == EmailServiceProvider.gmail:
                enqueue_gmail_watch(sync_queue, account.id)
            elif account.provider == EmailServiceProvider.outlook:
                enqueue_outlook_subscription(sync_queue, account.id)
            else:
                continue
            print(f"{account.email_account} ({account.provider.value}): watch job queued")
    if not accounts:
        print("No connected accounts.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
