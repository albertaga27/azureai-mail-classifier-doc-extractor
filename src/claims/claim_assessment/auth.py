import secrets
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request

from .config import Settings


@lru_cache(maxsize=8)
def key_client(tenant_id: str):
    return jwt.PyJWKClient(f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys")


def authorize(request: Request, settings: Settings, roles: set[str]) -> str:
    if settings.mode == "local":
        if settings.require_local_token:
            if secrets.compare_digest(request.headers.get("authorization", ""), f"Bearer {settings.local_api_token}"):
                return "local-synthetic-reviewer"
            raise HTTPException(401, "A local claims bearer token is required")
        if request.client and request.client.host in {"127.0.0.1", "::1"}:
            return "local-synthetic-reviewer"
        raise HTTPException(403, "Local fixture access accepts direct loopback requests only")
    authorization = request.headers.get("authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "An Entra bearer token is required")
    token = authorization.removeprefix("Bearer ")
    try:
        key = key_client(settings.tenant_id).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, key.key, algorithms=["RS256"], audience=settings.api_audience,
            issuer=f"https://login.microsoftonline.com/{settings.tenant_id}/v2.0", leeway=15,
            options={"require": ["exp", "iat", "aud", "iss", "oid", "tid"]},
        )
    except jwt.PyJWKClientError as error:
        raise HTTPException(503, "Token signing keys are unavailable") from error
    except jwt.PyJWTError as error:
        raise HTTPException(401, "Invalid or expired Entra token") from error
    if claims.get("tid") != settings.tenant_id or not isinstance(claims.get("roles"), list) or not roles.intersection(claims["roles"]):
        raise HTTPException(403, "The required claims application role is missing")
    return claims["oid"]