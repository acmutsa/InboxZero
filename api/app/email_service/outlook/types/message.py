from datetime import datetime
from email.utils import formataddr
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from app.email_service.types.message import EmailMessage

class EmailAddress(BaseModel):
    address: Optional[str] = None
    name: Optional[str] = None

class Recipient(BaseModel):
    emailAddress: EmailAddress

    @property
    def email_address(self) -> str:
        return formataddr((self.emailAddress.name or "", self.emailAddress.address)) if self.emailAddress.address else ""

class ItemBody(BaseModel):
    contentType: str
    content: str

class MessageHeader(BaseModel):
    name: str
    value: str

class Message(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    conversationId: Optional[str] = None
    parentFolderId: Optional[str] = None
    internetMessageId: Optional[str] = None
    subject: Optional[str] = None
    bodyPreview: Optional[str] = None
    body: Optional[ItemBody] = None
    from_user: Optional[Recipient] = Field(None, alias="from")
    replyTo: list[Recipient] = []
    toRecipients: list[Recipient] = []
    ccRecipients: list[Recipient] = []
    bccRecipients: list[Recipient] = []
    categories: list[str] = []
    isRead: Optional[bool] = None
    isDraft: Optional[bool] = None
    hasAttachments: Optional[bool] = None
    receivedDateTime: Optional[datetime] = None
    sentDateTime: Optional[datetime] = None
    internetMessageHeaders: list[MessageHeader] = []

    @property
    def sender(self) -> str:
        return self.from_user.email_address if self.from_user else ""

    @property
    def cc(self) -> Optional[str]:
        return self._join_recipients(self.ccRecipients)

    @property
    def bcc(self) -> Optional[str]:
        return self._join_recipients(self.bccRecipients)

    @staticmethod
    def _join_recipients(recipients: list[Recipient]) -> Optional[str]:
        addresses = [recipient.email_address for recipient in recipients if recipient.emailAddress.address]
        return ", ".join(addresses) or None

    @property
    def text(self) -> Optional[str]:
        return self.get_body("text/plain") or self.get_body("text/html")

    def get_body(self, mime_type: Literal["text/plain", "text/html"] = "text/plain") -> Optional[str]:
        if self.body is None: return None
        wanted = "text" if mime_type == "text/plain" else "html"
        return self.body.content if self.body.contentType.lower() == wanted else None

    def to_email(self) -> EmailMessage:
        return EmailMessage(
            id=self.id,
            sender=self.sender,
            cc=self.cc,
            bcc=self.bcc,
            subject=self.subject,
            labels=[self.parentFolderId] if self.parentFolderId else [],
            text=self.text,
            received_at=self.receivedDateTime,
            thread_id=self.conversationId or self.id,
        )
