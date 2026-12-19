import base64
import hashlib
import hmac
import json
import re
import time
from typing import Optional
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, status

from app.config import settings

_fernet_instance: Optional[Fernet] = None


def _get_fernet() -> Fernet:
    global _fernet_instance
    if _fernet_instance is not None:
        return _fernet_instance
    key = settings.FERNET_KEY.strip()
    if not key:
        # Derive an ephemeral dev key only if unset, avoiding silent crash in tests
        key = Fernet.generate_key().decode()
        settings.FERNET_KEY = key
    _fernet_instance = Fernet(key.encode() if isinstance(key, str) else key)
    return _fernet_instance


def encrypt_secret(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt secret with current FERNET_KEY.") from exc


SECRET_PLACEHOLDER_RE = re.compile(r"\{\{secret:([a-zA-Z0-9_\-]+)\}\}")


def resolve_secrets_in_text(text: str, resolver) -> str:
    """Resolve {{secret:name}} placeholders strictly inside the runner, never in LLM prompts."""
    if not text or "{{secret:" not in text:
        return text

    def _replace(match: re.Match) -> str:
        name = match.group(1)
        val = resolver(name)
        if val is None:
            raise KeyError(f"Secret placeholder '{{{{secret:{name}}}}}' not found in credentials store.")
        return val

    return SECRET_PLACEHOLDER_RE.sub(_replace, text)


def create_admin_token(email: str, ttl_seconds: int = 86400) -> str:
    payload = {"sub": email, "exp": int(time.time()) + ttl_seconds}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(settings.JWT_SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_admin_token(token: str) -> Optional[str]:
    if not token or "." not in token:
        return None
    try:
        body, sig = token.split(".", 1)
        expected = hmac.new(settings.JWT_SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(body + pad).decode())
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload.get("sub")
    except Exception:
        return None


def verify_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> str:
    """Accept either X-API-Key (automation/extension/scripts) or Bearer token (Dashboard admin session)."""
    if x_api_key and hmac.compare_digest(x_api_key, settings.API_KEY):
        return f"api_key"
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        user = verify_admin_token(token)
        if user:
            return user
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing authentication credentials.",
    )
