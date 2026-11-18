"""
Tests for the JWT helpers in utils_iwt.

A token encoded by the issuer project must decode in the audience project, and
every way the decoding can fail must come back as (False, None, message) with
its own message, never as an exception.
"""

import base64
import datetime
from datetime import timezone

import jwt
import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from tests.jwt_helpers import AUDIENCE, ISSUER, audience_request, sign

from django_dal.utils_iwt import (
    decode_jwt,
    encode_jwt,
    load_private_key,
    orginal_exception_msg,
    read_file_or_str_bytes,
    wildcards_get,
)


@pytest.fixture
def issuer_settings(key_pair):
    """Settings of the issuer project: private key and passphrase."""
    keys = {"local": {"private": key_pair["private"], "passphrase": b"secret"}}
    with override_settings(DJANGO_DAL_RSA_KEYS=keys):
        yield


@pytest.fixture
def audience_settings(key_pair):
    """Settings of the audience project: public key of the issuers matching a wildcard."""
    keys = {"remotes": {"public": {"issuer.*.org": key_pair["public"]}}}
    with override_settings(DJANGO_DAL_RSA_KEYS=keys):
        yield


@pytest.fixture
def issuer_request(rf, make_user):
    """Request of a logged user in the issuer project, with a session to forward."""
    request = rf.get("/", HTTP_HOST=ISSUER)
    request.user = make_user("anna")
    request.session = {"anno": 2024, "giorno": datetime.date(2024, 5, 1)}
    return request


def test_read_file_or_str_bytes(tmp_path):
    key_file = tmp_path / "key.pem"
    key_file.write_bytes(b"pem")
    assert read_file_or_str_bytes(key_file) == b"pem"
    assert read_file_or_str_bytes(b"inline") == b"inline"
    assert read_file_or_str_bytes(None) is None
    with pytest.raises(ImproperlyConfigured, match="File path configured in settings not found"):
        read_file_or_str_bytes(tmp_path / "missing.pem")
    with pytest.raises(ImproperlyConfigured, match="No path or bytes string configured in settings: text"):
        read_file_or_str_bytes("text")


def test_wildcards_get():
    keys = {"exact.org": 1, "*.example.org": 2, "host-?.org": 3}
    assert wildcards_get(keys, "exact.org") == 1
    assert wildcards_get(keys, "www.example.org") == 2
    assert wildcards_get(keys, "host-a.org") == 3
    assert wildcards_get(keys, "other.org") is None
    assert wildcards_get(keys, None) is None


def test_orginal_exception_msg():
    assert orginal_exception_msg(ValueError("bad")) == "due to ValueError: bad"


def test_load_private_key_is_cached(key_pair):
    first = load_private_key(key_pair["private"], b"secret")
    assert load_private_key(key_pair["private"], b"secret") is first


@pytest.mark.django_db
def test_encode_then_decode_carries_user_and_session(rf, key_pair, issuer_settings, issuer_request):
    token = encode_jwt(issuer_request, AUDIENCE, extra_payload={"cantina": 7})
    with override_settings(DJANGO_DAL_RSA_KEYS={"remotes": {"public": {ISSUER: key_pair["public"]}}}):
        authorized, payload, message = decode_jwt(audience_request(rf, token.encode()))
    assert (authorized, message) == (True, None)
    assert payload["remote_username"] == "anna"
    assert payload["remote_userid"] == issuer_request.user.pk
    assert payload["iss"] == "urn:{}".format(ISSUER)
    assert payload["aud"] == "urn:{}".format(AUDIENCE)
    assert (payload["anno"], payload["giorno"], payload["cantina"]) == (2024, "2024-05-01", 7)


@pytest.mark.django_db
def test_encode_with_key_file_and_explicit_issuer(rf, tmp_path, key_pair, issuer_request):
    key_file = tmp_path / "key.pem"
    key_file.write_bytes(key_pair["private"])
    keys = {"local": {"private": key_file, "passphrase": b"secret"}}
    with override_settings(DJANGO_DAL_RSA_KEYS=keys):
        token = encode_jwt(issuer_request, AUDIENCE, issuer="other.org", expiration=5)
    payload = jwt.decode(token, key_pair["public"], algorithms=["RS512"], audience="urn:{}".format(AUDIENCE))
    assert payload["iss"] == "urn:other.org"
    assert payload["exp"] - payload["iat"] == 5


def test_encode_without_key(rf):
    request = rf.get("/")
    request.user = AnonymousUser()
    with override_settings(DJANGO_DAL_RSA_KEYS={}):
        assert encode_jwt(request, AUDIENCE) is None
        with pytest.raises(ImproperlyConfigured, match="No RSA key found in settings"):
            encode_jwt(request, AUDIENCE, jwt_required=True)


@pytest.mark.django_db
def test_encode_with_an_invalid_key(issuer_request):
    with override_settings(DJANGO_DAL_RSA_KEYS={"local": {"private": b"not a key"}}):
        with pytest.raises(ImproperlyConfigured) as error:
            encode_jwt(issuer_request, AUDIENCE)
        assert str(error.value) == "Unable to ecode JWT token"
        with pytest.raises(ImproperlyConfigured, match="Unable to ecode JWT tokendue to ValueError"):
            encode_jwt(issuer_request, AUDIENCE, debug=True)


@pytest.mark.parametrize(
    "body, referer, settings_keys, message",
    [
        (b"", ISSUER, {}, "No bytes string found in request data"),
        (
            base64.b64encode(b'{"typ":"XY"}') + b".e30.sig",
            ISSUER,
            {},
            "No bytes string with typ:JWT found in request data",
        ),
        (None, None, {}, "No Referer found in request headers"),
        (None, "unknown.org", None, "No RSA key found in settings: DJANGO_DAL_RSA_KEYS.remotes.public.unknown.org"),
        (b"plain text", ISSUER, {}, "Unable to find JWT in request data"),
    ],
)
def test_decode_without_a_usable_jwt(rf, key_pair, body, referer, settings_keys, message):
    token = sign(key_pair).encode() if body is None else body
    keys = {"remotes": {"public": {ISSUER: key_pair["public"]}}} if settings_keys is None else settings_keys
    with override_settings(DJANGO_DAL_RSA_KEYS=keys):
        request = audience_request(rf, token, referer=referer)
        assert decode_jwt(request) == (True, None, None)
        assert decode_jwt(request, jwt_required=True) == (False, None, message)


def test_decode_without_a_jwt_in_debug_tells_the_cause(rf):
    request = audience_request(rf, b"plain text")
    authorized, payload, message = decode_jwt(request, jwt_required=True, debug=True)
    assert message.startswith("Unable to find JWT in request datadue to ")


@pytest.mark.parametrize(
    "claims, host, message",
    [
        ({"exp": datetime.datetime(2000, 1, 1, tzinfo=timezone.utc)}, AUDIENCE, "JWT token expired"),
        ({"iss": "urn:someone.else"}, AUDIENCE, "JWT invalid issuer"),
        ({}, "other-audience", "JWT invalid audience"),
        ({"nbf": datetime.datetime(2999, 1, 1, tzinfo=timezone.utc)}, AUDIENCE, "JWT token is not yet valid (nbf)"),
        ({"remote_username": None}, AUDIENCE, "JWT invalid token"),
    ],
)
def test_decode_an_invalid_jwt(rf, key_pair, audience_settings, claims, host, message):
    request = audience_request(rf, sign(key_pair, **claims).encode(), host=host)
    assert decode_jwt(request) == (False, None, message)


def test_decode_with_an_unreadable_public_key(rf, key_pair):
    request = audience_request(rf, sign(key_pair).encode())
    with override_settings(DJANGO_DAL_RSA_KEYS={"remotes": {"public": {ISSUER: b"garbage"}}}):
        assert decode_jwt(request) == (False, None, "Unable to decode JWT token")
        authorized, payload, message = decode_jwt(request, debug=True)
    assert message.startswith("Unable to decode JWT tokendue to InvalidKeyError")
