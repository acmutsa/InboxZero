from app.ai_pipeline.types.email_state import EmailState
from app.ai_pipeline.agents import agent_bin,agent_draft
from app.ai_pipeline.llm_input import format_email_for_llm
from app.ai_pipeline.categorize import categorize_skip_reason
from app.ai_pipeline.categorize import inherited_category
from app.ai_pipeline.categorize import provider_category_id
from app.db.session import SessionLocal
from app.email_service.types.error import EmailServiceError
from app.email_service.types.message import EmailMessage
from app.email_service.types.thread import EmailThread
from app.repositories.category import category_find_or_create_default
from app.repositories.email import email_set_category
import logging
import re
from email.utils import parseaddr
from app.constants import AUTO_SUBJECTS
from app.constants import NO_REPLY_KEYWORDS


logger = logging.getLogger(__name__)


def ai_bin_node(state: EmailState):
    out = agent_bin.invoke({"messages": [("user", format_email_for_llm(state))]}, context=state["user"])
    return {"raw_output": out["messages"][-1].text}

def ai_draft_node(state: EmailState):
    out = agent_draft.invoke({"messages": [("user", format_email_for_llm(state))]}, context=state["user"])
    return {"raw_output": out["messages"][-1].text}


def code_check_node(state:EmailState):
    thread, message, user = state["thread"], state["message"], state["user"]
    reason = skip_reason(
        state["label_ids"],
        state["headers"],
        my_email=user.email,
        thread=thread,
        message=message,
    )
    categorize_reason = categorize_skip_reason(state["label_ids"], user.categories)

    # A reply keeps the category of the conversation it belongs to; the bin gate only
    # picks a new one when nothing earlier in the thread was categorized.
    category = None
    if (
        reason is None
        and categorize_reason is None
        and state["email_id"] is not None
        and is_reply(thread, message, state["headers"])
    ):
        with SessionLocal() as db:
            category = inherited_category(db, state["email_id"], earlier_message_ids(thread, message), user.categories)

    return {
        "skip_reason": reason,
        "categorize_skip_reason": categorize_reason,
        "category": category,
    }


def categorize_node(state: EmailState):
    category = state.get("category")
    if state.get("categorize_skip_reason") is not None or category is None:
        return {}

    if state["email_id"] is not None:
        with SessionLocal() as db:
            category_id = category.id
            if category_id is None:
                category_id = category_find_or_create_default(
                    db, state["user"].user_id, category.name, category.description,
                ).id
            email_set_category(db, state["email_id"], category_id)
            db.commit()

    if state["provider"] is not None:
        try:
            provider = state["provider"]
            provider.assign_category(state["message_id"], provider_category_id(provider, category.name))
        except EmailServiceError:
            logger.exception(
                "Could not apply category in the mailbox",
                extra={"email_id": str(state["email_id"]), "category": category.name},
            )
    logger.info(f"Categorized: {category.name}")
    return {}


def record_skip(state: EmailState):
    logger.info(f"Skipped: {state['skip_reason']}")
    return {}


def handle_failure(state: EmailState):
    logger.info(f"Failed at: {state['error']}")
    return {}

def is_no_reply(header_from: str) -> bool:
    _, email = parseaddr(header_from)         
    local_part = email.split("@")[0].lower()   
    normalized = re.sub(r"[^a-z0-9]", "", local_part)
    return any(word in normalized for word in list(NO_REPLY_KEYWORDS))



SENT_LABEL = "SENT"
DRAFT_LABEL = "DRAFT"


def _is_newer(message: EmailMessage, than: EmailMessage) -> bool:
    if message.received_at is None or than.received_at is None:
        return False
    return message.received_at > than.received_at


def _is_sent_by_me(message: EmailMessage, my_email: str) -> bool:
    # Gmail marks sent mail with a SENT label; Outlook has no such label, so also match the sender.
    return SENT_LABEL in message.labels or parseaddr(message.sender)[1].lower() == my_email.lower()


def _conversation(thread: EmailThread, message: EmailMessage) -> list[EmailMessage]:
    """Every other non-draft message in the thread."""
    return [m for m in thread.messages if m.id != message.id and DRAFT_LABEL not in m.labels]


def _older_than(thread: EmailThread, message: EmailMessage) -> list[EmailMessage]:
    return [m for m in _conversation(thread, message) if _is_newer(message, than=m)]


def _newer_than(thread: EmailThread, message: EmailMessage) -> list[EmailMessage]:
    return [m for m in _conversation(thread, message) if _is_newer(m, than=message)]


def is_reply(thread: EmailThread, message: EmailMessage, headers: dict) -> bool:
    """True when the message continues an existing conversation (reply headers or older messages in the thread)."""
    h = {k.lower(): v for k, v in headers.items()}
    return bool(h.get("in-reply-to") or h.get("references") or _older_than(thread, message))


def earlier_message_ids(thread: EmailThread, message: EmailMessage) -> list[str]:
    """Ids of the non-draft messages received before this one, newest first."""
    older = sorted(_older_than(thread, message), key=lambda m: m.received_at, reverse=True)
    return [m.id for m in older]


def previous_message_id(thread: EmailThread, message: EmailMessage) -> str | None:
    """Id of the most recent non-draft message received before this one, if any."""
    return next(iter(earlier_message_ids(thread, message)), None)


def thread_skip_reason(thread: EmailThread, message: EmailMessage, my_email: str) -> str | None:
    newer = _newer_than(thread, message)
    if any(_is_sent_by_me(m, my_email) for m in newer):
        return "already replied in thread"
    if newer:
        return "newer message in thread"
    return None


def skip_reason(
    labels,
    headers: dict,
    my_email: str,
    thread: EmailThread,
    message: EmailMessage,
) -> str | None:
    labels = set(labels)
    h = {k.lower(): v for k, v in headers.items()}
    sender = parseaddr(h.get("from", ""))[1].lower()
    subject = h.get("subject", "").lower()

    if sender == my_email.lower():
        return "sent by me"
    if is_no_reply(h.get("from", "")) or is_no_reply(h.get("reply-to", "")):
        return "no-reply sender"
    if h.get("auto-submitted", "no").lower() != "no":
        return "auto-submitted"
    if any(k in h for k in ("x-autoreply", "x-autorespond", "x-auto-response-suppress")):
        return "auto-responder"
    if h.get("return-path", "").strip() == "<>":
        return "bounce"
    if subject.startswith(AUTO_SUBJECTS):
        return "auto-reply subject"
    if h.get("precedence", "").lower() in ("bulk", "list", "junk"):
        return "bulk mail"
    if "list-unsubscribe" in h or "list-id" in h:
        return "mailing list"
    if any(f in h.get("authentication-results", "").lower()
           for f in ("spf=fail", "dkim=fail", "dmarc=fail")):
        return "failed authentication"
    return thread_skip_reason(thread, message, my_email)

