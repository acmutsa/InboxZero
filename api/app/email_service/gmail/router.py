import logging
import requests
import uuid

from datetime import datetime
from datetime import timezone

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import status

from oauthlib.oauth2.rfc6749.errors import OAuth2Error
from oauthlib.oauth2.rfc6749.errors import InvalidGrantError

from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.autorization_url import AuthorizationUrl
from app.models.connect_gmail_request import ConnectGmailRequest
from app.models.decoded_jwt import DecodedJWT
from app.models.gmail_callback_request import GmailCallbackRequest

from app.auth import google_state_jwt
from app.auth.jwt import decode

from app.db.schema import EmailServiceProvider
from app.db.session import get_db

from app.email_service.gmail.calendar import GoogleCalendarService
from app.email_service.gmail.oauth import GoogleOAuth
from app.email_service.gmail.token_manager import GmailTokenManager
from app.email_service.gmail.types.calendar_event import CalendarEvent
from app.email_service.gmail.types.error import GmailServiceError
from app.email_service.gmail.types.error import MissingScopesError

from app.repositories.email_account import create_email_account
from app.repositories.email_account import email_account_find_one_by_email_and_user_id
from app.repositories.email_account import email_account_find_one_by_email_id_and_user_id
from app.repositories.email_account_token import create_tokens
from app.repositories.user import user_find_one_by_clerk_id

auth_gmail_router = APIRouter(prefix="/auth/google", tags=["gmail-connect"])
logger = logging.getLogger(__name__)


@auth_gmail_router.post(
    "/connect-gmail",
    response_model=AuthorizationUrl,
    status_code=status.HTTP_200_OK,
)
def connect_gmail(
    body: ConnectGmailRequest,
    decoded_jwt: DecodedJWT = Depends(decode),
    oauth: GoogleOAuth = Depends(GoogleOAuth),
):
    state = google_state_jwt.encode(decoded_jwt.user_id, body.gmail)
    url = oauth.get_authorization_url(state=state, gmail=body.gmail)

    return AuthorizationUrl(
        authorization_url=url
    )

@auth_gmail_router.post(
    "/callback",
    status_code=status.HTTP_200_OK,
)
def callback(
    body: GmailCallbackRequest,
    decoded_jwt: DecodedJWT = Depends(decode),
    oauth: GoogleOAuth = Depends(GoogleOAuth),
    db: Session = Depends(get_db)
):
    user_id = decoded_jwt.user_id
    state = google_state_jwt.decode(body.state, user_id)

    try:
        credentials = oauth.exchange_code(body.state, body.code)

    except MissingScopesError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Gmail access wasn't granted. Please connect again and tick the box that allows access to your Gmail.",
        )

    except InvalidGrantError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This sign-in link was already used or expired. Please connect Gmail again.",
        )

    except OAuth2Error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Gmail connection isn't available right now. Please try again later.",
        )

    except requests.RequestException:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="We couldn't reach Google. Please try again.",
        )

    try:
        email = oauth.get_verified_email(credentials)

    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="We couldn't verify your Google account. Please try again.",
        )

    if email.lower() != state.gmail.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"You signed in as {email}, expected {state.gmail}"
        )

    if not credentials.refresh_token:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Google didn't grant offline access. Please connect Gmail again.",
        )

    expires_at = credentials.expiry.replace(tzinfo=timezone.utc) if credentials.expiry else None

    try:
        user = user_find_one_by_clerk_id(db, user_id)

        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Account not found. Please create an account first.",
            )
        
        email_account = email_account_find_one_by_email_and_user_id(db, email, user.id)

        if email_account is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="This Gmail account is already connected.",
            )

        account = create_email_account(db, user, email, EmailServiceProvider.gmail)
        create_tokens(db, account, credentials.token, credentials.refresh_token, expires_at)
        db.commit()

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This Gmail account is already connected.",
        )

    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to save Gmail. Please try again later.",
        )

    return {
        "email": email,
        "connected": True
    }

@auth_gmail_router.get(
    "/calendar/events",
    response_model=list[CalendarEvent],
    status_code=status.HTTP_200_OK,
)
def list_calendar_events(
    account_id: uuid.UUID,
    time_min: datetime,
    time_max: datetime,
    decoded_jwt: DecodedJWT = Depends(decode),
    db: Session = Depends(get_db),
):
    user = user_find_one_by_clerk_id(db, decoded_jwt.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")

    account = email_account_find_one_by_email_id_and_user_id(db, account_id, user.id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email account not found.")

    try:
        return GoogleCalendarService(GmailTokenManager(account)).list_events(time_min, time_max)
    except GmailServiceError as error:
        raise HTTPException(status_code=error.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(error))
