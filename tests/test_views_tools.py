"""
Tests for the media view, the check_dal_subclass command and the ArrayToString aggregate.

The media view serves a file only to who may see a row pointing at it, so each
answer is checked on the status and on the bytes that come back.
"""

import pytest
from django.core.management import call_command
from django.db.models import F
from django.http import Http404
from django.test import override_settings
from tests.testapp.models import Document, Farm

from django_dal.db.postgres.aggregates import ArrayToString
from django_dal.views_mal import BaseSendFileView

pytestmark = pytest.mark.django_db


@pytest.fixture
def media(tmp_path):
    """MEDIA_ROOT with a private and a public file."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "report.txt").write_bytes(b"report")
    (tmp_path / "public").mkdir()
    (tmp_path / "public" / "logo.txt").write_bytes(b"logo")
    with override_settings(MEDIA_ROOT=str(tmp_path)):
        yield tmp_path


def content(response):
    """Bytes of a file response."""
    return b"".join(response.streaming_content)


def test_public_rule_serves_without_login(client, media):
    with override_settings(DJANGO_DAL_RULES=[{"name": "no regex"}, {"regex": r"^public/"}]):
        response = client.get("/dal/media/public/logo.txt")
    assert response.status_code == 200
    assert content(response) == b"logo"


@pytest.mark.parametrize(
    "path",
    [
        "public/../docs/report.txt",
        "public/%2e%2e/docs/report.txt",
        "public/..%2fdocs/report.txt",
        "public/./../docs/report.txt",
    ],
)
def test_public_rule_does_not_climb_out_of_its_folder(client, media, path):
    """The public rule applies to the normalized path: public/../docs is docs, which needs the login."""
    with override_settings(DJANGO_DAL_RULES=[{"regex": r"^public/"}]):
        response = client.get("/dal/media/" + path)
    assert response.status_code == 401


def test_serve_stays_below_media_root(rf, media):
    """A path that resolves outside MEDIA_ROOT is not found, whoever asks for it."""
    (media.parent / "outside.txt").write_bytes(b"outside")
    view = BaseSendFileView()
    view.request = rf.get("/")
    with pytest.raises(Http404):
        view.serve("../outside.txt")


def test_anonymous_user_is_unauthorized(client, media):
    response = client.get("/dal/media/docs/report.txt")
    assert (response.status_code, response.content) == (401, b"Unauthorized")


def test_user_who_sees_the_row_gets_the_file(client, media, make_user):
    user = make_user("anna", perms=["testapp.view_document"])
    Document._base_manager.create(title="report", owner=user, file="docs/report.txt")
    client.force_login(user)
    response = client.get("/dal/media/docs/report.txt")
    assert response.status_code == 200
    assert content(response) == b"report"


def test_file_without_a_visible_row_is_forbidden(client, media, make_user):
    owner = make_user("owner")
    Document._base_manager.create(title="report", owner=owner, file="docs/report.txt")
    client.force_login(make_user("anna", perms=["testapp.view_farm"]))
    assert client.get("/dal/media/docs/report.txt").status_code == 403
    client.force_login(make_user("bert", perms=["testapp.view_document"]))
    assert client.get("/dal/media/docs/other.txt").status_code == 403


def test_path_to_clean_is_redirected(client, media, make_user):
    client.force_login(make_user("anna"))
    response = client.get("/dal/media/docs%5Creport.txt")
    assert (response.status_code, response["Location"]) == (302, "docs/report.txt")


def test_without_media_root_the_file_is_not_found(client, make_user):
    user = make_user("anna", perms=["testapp.view_document"])
    Document._base_manager.create(title="report", owner=user, file="docs/report.txt")
    client.force_login(user)
    with override_settings(MEDIA_ROOT=""):
        assert client.get("/dal/media/docs/report.txt").status_code == 404


@pytest.mark.parametrize(
    "path, expected",
    [
        ("docs/report.txt", ("docs/report.txt", True)),
        ("/docs/report.txt", ("docs/report.txt", True)),
        ("docs/../../etc/passwd", ("etc/passwd", False)),
        ("docs/%2E%2E/%2E%2E/etc", ("etc", False)),
        ("docs/sub\\file.txt", ("docs/sub/file.txt", False)),
    ],
)
def test_clear_path(path, expected):
    assert BaseSendFileView().clear_path(path) == expected


def test_identify_path():
    view = BaseSendFileView()
    assert view.identify_path("Docs/report.txt", r"^docs/") is True
    assert view.identify_path("public/report.txt", r"^docs/") is False


def test_empty_path_is_not_found(rf, make_user):
    request = rf.get("/")
    request.user = make_user("anna")
    with pytest.raises(Http404):
        BaseSendFileView.as_view()(request, path="")


def test_check_dal_subclass_lists_the_models_outside_the_dal(capsys):
    call_command("check_dal_subclass")
    lines = capsys.readouterr().out.splitlines()
    assert "testapp.legacy TEST model: False TEST manager: False" in lines
    assert "testapp.item TEST model: False TEST manager: False" in lines
    assert "auth.user TEST model: False TEST manager: False" in lines
    assert not [line for line in lines if line.split(" ")[0] in ("testapp.farm", "testapp.node", "testapp.tenant")]


def test_array_to_string_sql():
    queryset = Farm._base_manager.annotate(joined=ArrayToString(F("name"), ";", "n/a"))
    sql, params = queryset.query.sql_with_params()
    assert 'ARRAY_TO_STRING("testapp_farm"."name", %s, %s) AS "joined"' in sql
    assert params == (";", "n/a")
