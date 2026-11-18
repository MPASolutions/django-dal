"""Helpers to build the requests and the tokens of the JWT tests."""

import datetime
from datetime import timezone

import jwt

ISSUER = "issuer.example.org"
AUDIENCE = "testserver"


def audience_request(rf, token, referer=ISSUER, host=AUDIENCE):
    """POST request reaching the audience project with the token as body."""
    headers = {"HTTP_HOST": host}
    if referer is not None:
        headers["HTTP_REFERER"] = referer
    return rf.generic("POST", "/", data=token, content_type="text/plain", **headers)


def sign(key_pair, **claims):
    """Token as the issuer signs it, with the claims given replacing the defaults (None drops one)."""
    now = datetime.datetime.now(tz=timezone.utc)
    payload = {
        "exp": now + datetime.timedelta(seconds=30),
        "nbf": now,
        "iat": now,
        "iss": "urn:{}".format(ISSUER),
        "aud": "urn:{}".format(AUDIENCE),
        "remote_userid": 1,
        "remote_username": "anna",
    }
    payload.update(claims)
    return jwt.encode({k: v for k, v in payload.items() if v is not None}, key_pair["key"], algorithm="RS512")
