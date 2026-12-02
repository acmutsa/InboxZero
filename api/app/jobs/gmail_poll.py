"""Sync new Gmail mail by hand, without users.watch or Pub/Sub (for local testing).

    docker compose exec api python -m app.jobs.gmail_poll            # all Gmail accounts
    docker compose exec api python -m app.jobs.gmail_poll --email me@gmail.com

First run on an account: records the mailbox's current history id as the starting point
and syncs nothing, so old inbox mail isn't drafted. Send yourself a test email, then run
it again: it enqueues the same sync job a webhook would, and the sync/draft workers pick
it up (watch `docker compose logs -f sync-worker draft-worker`).
"""
import argparse
import sys

from app.db.schema import EmailAccount
from app.db.schema import EmailServiceProvider
from app.db.session import SessionLocal
from app.email_service.gmail.gmail import GmailService
from app.email_service.gmail.token_manager import GmailTokenManager
from app.queue.redis import enqueue_new_gmail
from app.queue.redis import sync_queue

SYNC_JOB = "app.jobs.gmail_sync.sync_gmail_job"


def poll(email: str | None = None) -> int:
    with SessionLocal() as db:
        query = db.query(EmailAccount).filter(
            EmailAccount.provider == EmailServiceProvider.gmail,
            EmailAccount.deleted_at.is_(None),
        )
        if email is not None:
            query = query.filter(EmailAccount.email_account == email.lower())
        accounts = query.all()

        if not accounts:
            print("No connected Gmail accounts found; connect one from the Profile page first.", file=sys.stderr)
            return 1

        for account in accounts:
            current = GmailService(GmailTokenManager(account)).get_profile().historyId

            if account.gmail_history_id is None:
                account.gmail_history_id = current
                db.commit()
                print(f"{account.email_account}: starting point set (history {current}). Send a test email, then run this again.")
                continue

            job_id = enqueue_new_gmail(SYNC_JOB, sync_queue, account.id, int(current))
            print(f"{account.email_account}: sync enqueued (job {job_id}), mail since history {account.gmail_history_id}")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email", help="Only poll this Gmail address")
    return poll(parser.parse_args().email)


if __name__ == "__main__":
    sys.exit(main())
