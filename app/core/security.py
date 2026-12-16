import hashlib

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models import FeedCredential, ReaderCredential

bearer_scheme = HTTPBearer(auto_error=False)


def hash_token(token: str) -> str:
    # Tokens are 256-bit random values, so a fast hash is sufficient;
    # only the hash is stored and it is never logged.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _token_hash(credentials: HTTPAuthorizationCredentials | None) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return hash_token(credentials.credentials)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _forbidden() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Credential is not allowed to use this endpoint",
    )


def get_feed_credential(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> FeedCredential:
    token_hash = _token_hash(credentials)

    credential = db.scalar(
        select(FeedCredential).where(FeedCredential.token_hash == token_hash)
    )
    if credential is not None:
        return credential

    # A valid reader token is authenticated but not authorised to ingest.
    if db.scalar(
        select(ReaderCredential.id).where(
            ReaderCredential.token_hash == token_hash
        )
    ):
        raise _forbidden()

    raise _unauthorized()


def get_reader_credential(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> ReaderCredential:
    token_hash = _token_hash(credentials)

    credential = db.scalar(
        select(ReaderCredential).where(
            ReaderCredential.token_hash == token_hash
        )
    )
    if credential is not None:
        return credential

    if db.scalar(
        select(FeedCredential.id).where(FeedCredential.token_hash == token_hash)
    ):
        raise _forbidden()

    raise _unauthorized()
