import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user_context import CategoryOption
from app.constants import DEFAULT_CATEGORIES
from app.db.schema import Category
from app.db.schema import Email
from app.repositories.category import category_find_all_by_user_id
from app.email_service.provider import EmailProvider
from app.email_service.types.category import EmailCategoryCreateRequest

# EmailMessage.labels holds provider label IDs as plain strings (Gmail: "SPAM", "SENT", ...).
CATEGORIZE_SKIP_LABELS = {"DRAFT", "SPAM", "TRASH", "SENT"}


def categorize_skip_reason(labels, categories: tuple[CategoryOption, ...]) -> str | None:
    skipped = set(labels) & CATEGORIZE_SKIP_LABELS
    if skipped:
        return f"label: {', '.join(sorted(skipped))}"
    if not categories:
        return "no categories"
    return None


def inherited_category(
    db: Session,
    email_id: uuid.UUID,
    earlier_message_ids: list[str],
    categories: tuple[CategoryOption, ...],
) -> CategoryOption | None:
    """Category of the most recent earlier message in the thread that is already categorized in the DB.

    `earlier_message_ids` are provider message ids, newest first. Returns None when none of them
    are stored with a category (e.g. the thread started before the account was connected).
    """
    if not earlier_message_ids:
        return None

    account_id = select(Email.email_account_id).where(Email.id == email_id).scalar_subquery()
    rows = db.execute(
        select(Email.provider_message_id, Email.category_id).where(
            Email.email_account_id == account_id,
            Email.provider_message_id.in_(earlier_message_ids),
            Email.category_id.is_not(None),
        )
    ).all()
    category_by_message = {provider_message_id: category_id for provider_message_id, category_id in rows}
    options_by_id = {category.id: category for category in categories if category.id is not None}

    for message_id in earlier_message_ids:
        category = options_by_id.get(category_by_message.get(message_id))
        if category is not None:
            return category
    return None


def merge_categories(saved: list[Category]) -> list[CategoryOption]:
    default_names = {default["category_name"].lower() for default in DEFAULT_CATEGORIES}
    saved_by_name = {category.category_name.lower(): category for category in saved}

    custom = sorted(
        (category for category in saved if category.category_name.lower() not in default_names),
        key=lambda category: category.category_name.lower(),
    )
    options = [_from_row(category) for category in custom]

    for default in DEFAULT_CATEGORIES:
        row = saved_by_name.get(default["category_name"].lower())
        options.append(
            _from_row(row) if row is not None
            else CategoryOption(name=default["category_name"], description=default["category_description"])
        )
    return options


def load_category_options(db: Session, user_id: uuid.UUID) -> list[CategoryOption]:
    return merge_categories(category_find_all_by_user_id(db, user_id))


def _from_row(category: Category) -> CategoryOption:
    return CategoryOption(id=category.id, name=category.category_name, description=category.category_description)


def provider_category_id(provider: EmailProvider, name: str) -> str:
    """Id of the mailbox folder/label called `name`, creating it if the mailbox has none."""
    wanted = name.strip().lower()
    for existing in provider.get_categories().categories:
        if existing.name.strip().lower() == wanted:
            return existing.id
    return provider.create_category(EmailCategoryCreateRequest(name=name)).id
