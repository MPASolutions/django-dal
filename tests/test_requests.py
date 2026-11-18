"""
Tests for the ways a request fills the context: middleware, basic and JWT login, DRF.

The view under test answers with what cxpr holds while it runs and with the
farms the row filter lets through, so each test sees the effect on the data.
"""

import base64
import datetime

import pytest
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import override_settings
from rest_framework.request import Request
from tests.jwt_helpers import ISSUER, audience_request, sign

from django_dal.authentication import DALBasicAuthentication
from django_dal.params import cxpr
from django_dal.utils_authentication import authorize, get_basic_auth

pytestmark = pytest.mark.django_db


def basic(username, password):
    """Value of a basic Authorization header."""
    return "Basic " + base64.b64encode("{}:{}".format(username, password).encode()).decode()


def with_session(request):
    """Request with a session and an anonymous user, as the middlewares leave it."""
    SessionMiddleware(lambda request: None).process_request(request)
    request.user = AnonymousUser()
    return request


def test_middleware_fills_the_context_from_the_request(client, tenants):
    client.force_login(tenants["alice"])
    response = client.get("/context/")
    assert response.json() == {"user": "alice", "group": None, "anno": None, "farms": ["north-farm1", "north-farm2"]}


def test_middleware_reads_the_post_params(client, tenants, make_user):
    client.force_login(make_user("carl", groups=["cantina"], perms=["testapp.view_farm"]))
    response = client.post("/context/", {"anno": "2025"})
    assert response.json() == {"user": "carl", "group": "cantina", "anno": 2025, "farms": []}


def test_middleware_clears_the_previous_context(client, tenants, as_user):
    as_user(tenants["alice"], anno=2020)
    response = client.get("/context/")
    assert response.json() == {
        "user": None,
        "group": None,
        "anno": None,
        "farms": ["north-farm1", "north-farm2", "south-farm1", "south-farm2"],
    }


def test_cxpr_info_is_for_superusers_only(client, make_user):
    client.force_login(make_user("anna"))
    assert client.get("/dal/cxpr/").status_code == 302

    root = make_user("root", is_superuser=True)
    client.force_login(root)
    response = client.get("/dal/cxpr/")
    assert response["Content-Type"] == "text/plain"
    text = response.content.decode()
    assert text.startswith("Context parameters:\nuser: root (Current user")
    assert '{"name": "user", "value": %d}' % root.pk in text
    assert text.endswith("Checksum:\n" + cxpr.get_checksum())


def test_get_basic_auth_reads_the_credentials(rf):
    request = rf.get("/", HTTP_AUTHORIZATION=basic("anna", "p:w"))
    assert get_basic_auth(request) == ("anna", "p:w", None)


def test_get_basic_auth_without_header(rf):
    assert get_basic_auth(rf.get("/")) == (None, None, "Invalid header, no autentication provided.")


@pytest.mark.parametrize("header", ["Bearer abc", "Basic a b", "Basic YW5uYTpwdw== extra", "Basic ab"])
def test_get_basic_auth_refuses_a_malformed_header(rf, header):
    userid, password, message = get_basic_auth(rf.get("/", HTTP_AUTHORIZATION=header))
    assert (userid, password) == (None, None)
    assert message.startswith("Invalid basic header.")


@pytest.mark.parametrize(
    "header, message",
    [
        ("Bearer abc", "Invalid basic header."),
        ("Basic a b", "Invalid basic header. Credentials string should not contain spaces."),
    ],
)
def test_get_basic_auth_reports_the_first_problem(rf, header, message):
    assert get_basic_auth(rf.get("/", HTTP_AUTHORIZATION=header))[2] == message


def test_get_basic_auth_refuses_characters_outside_base64(rf):
    message = "Invalid basic header. Credentials not correctly base64 encoded."
    assert get_basic_auth(rf.get("/", HTTP_AUTHORIZATION="Basic !!!")) == (None, None, message)


def test_get_basic_auth_of_an_empty_header(rf):
    assert get_basic_auth(rf.get("/", HTTP_AUTHORIZATION="")) == (None, None, "Invalid basic header.")


def test_get_basic_auth_reads_the_raw_authorization_key(rf):
    request = rf.get("/")
    request.META["Authorization"] = basic("anna", "pw")
    assert get_basic_auth(request) == ("anna", "pw", None)


def test_get_basic_auth_without_credentials(rf):
    request = rf.get("/", HTTP_AUTHORIZATION="Basic")
    assert get_basic_auth(request) == (None, None, "Invalid basic header. No credentials provided.")


def test_authorize_an_already_logged_user(rf, tenants):
    request = rf.post("/", {"anno": "2023"})
    request.user = tenants["bob"]
    assert authorize(request) == (True, None)
    assert (cxpr.user, cxpr.anno) == (tenants["bob"], 2023)


def test_authorize_with_basic_credentials_logs_in(rf, tenants):
    request = with_session(rf.get("/", HTTP_AUTHORIZATION=basic("alice", "pw")))
    assert authorize(request) == (True, None)
    assert request.user == tenants["alice"]
    assert request.session["_auth_user_id"] == str(tenants["alice"].pk)
    assert cxpr.user == tenants["alice"]


@pytest.mark.parametrize(
    "header, message",
    [
        (basic("alice", "wrong"), "User is not active"),
        (basic("ghost", "pw"), "User is not active"),
        ("Basic !!!", "Invalid basic header. Credentials not correctly base64 encoded."),
        ("Basic ab", "Invalid basic header. Credentials not correctly base64 encoded."),
    ],
)
def test_authorize_refuses_bad_credentials(rf, tenants, header, message):
    request = with_session(rf.get("/", HTTP_AUTHORIZATION=header))
    assert authorize(request) == (False, message)
    assert cxpr.user is None


def test_authorize_refuses_an_inactive_user(rf, make_user):
    make_user("sleepy", is_active=False)
    request = with_session(rf.get("/", HTTP_AUTHORIZATION=basic("sleepy", "pw")))
    assert authorize(request) == (False, "User is not active")


def test_authorize_with_jwt_adds_the_payload_to_the_session(rf, tenants, key_pair):
    token = sign(key_pair, cantina=7, _auth_user_id="999").encode()
    request = with_session(audience_request(rf, token))
    request.META["HTTP_AUTHORIZATION"] = basic("alice", "pw")
    with override_settings(DJANGO_DAL_RSA_KEYS={"remotes": {"public": {ISSUER: key_pair["public"]}}}):
        assert authorize(request) == (True, None)
    assert request.session["cantina"] == 7
    assert request.session["remote_username"] == "anna"
    assert request.session["_auth_user_id"] == str(tenants["alice"].pk)


def test_authorize_with_an_expired_jwt_is_refused(rf, tenants, key_pair):
    token = sign(key_pair, exp=datetime.datetime(2000, 1, 1, tzinfo=datetime.timezone.utc)).encode()
    request = with_session(audience_request(rf, token))
    request.META["HTTP_AUTHORIZATION"] = basic("alice", "pw")
    with override_settings(DJANGO_DAL_RSA_KEYS={"remotes": {"public": {ISSUER: key_pair["public"]}}}):
        assert authorize(request) == (False, "JWT token expired")
    assert request.user.is_authenticated is False


def test_basic_login_decorator(client, tenants):
    assert client.get("/protected/").status_code == 403
    assert client.get("/protected/", HTTP_AUTHORIZATION=basic("alice", "wrong")).status_code == 403
    response = client.get("/protected/", HTTP_AUTHORIZATION=basic("alice", "pw"))
    assert response.json() == {"user": "alice"}


def test_drf_basic_authentication_fills_the_context(rf, tenants):
    request = Request(rf.get("/", HTTP_AUTHORIZATION=basic("bob", "pw")))
    user, auth = DALBasicAuthentication().authenticate(request)
    assert user == tenants["bob"]
    assert cxpr.user == tenants["bob"]


def test_drf_basic_authentication_without_header_leaves_the_context(rf, tenants, as_user):
    as_user(tenants["alice"])
    assert DALBasicAuthentication().authenticate(Request(rf.get("/"))) is None
    assert cxpr.user == tenants["alice"]
