"""Audit of the routes an anonymous user reaches, from the views alone and with anonymous requests."""

import json
import socket
from io import StringIO

import pytest
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from tests.testapp.models import Tenant

from django_dal.management.commands import dal_audit_anonymous

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def audit_urls(settings):
    """Route the views of tests.audit_urls."""
    settings.ROOT_URLCONF = "tests.audit_urls"


def audit(*args):
    """Output of the command in JSON, every route included, as a dict by route."""
    stdout = StringIO()
    call_command("dal_audit_anonymous", *args, "--format", "json", "--all", stdout=stdout)
    output = json.loads(stdout.getvalue())
    return output["summary"], {row["route"]: row for row in output["routes"]}


LOGIN = {
    "/anonymous/": ("no", "no login check found"),
    "/logged/": ("yes", "login_required"),
    "/public/": ("no", "no login check found"),
    "/checked/": ("unknown", "check in the view"),
    "/run/": ("no", "no login check found"),
    "/writing/": ("no", "no login check found"),
    "/network/": ("no", "no login check found"),
    "/farms/<int:pk>/": ("no", "no login check found"),
    "/farms/<int:pk>/login/": ("yes", "LoginRequiredMixin"),
    "/decorated/": ("yes", "login_required on dispatch"),
    "/webix/": ("yes", "django_webix has_view_permission"),
    "/webix/project/": ("yes", "django_webix has_view_permission"),
    "/webix/open/": ("no", "django_webix check_permissions = False"),
    "/api/farms/": ("yes", "DRF IsAuthenticated"),
    "/api/open/": ("no", "DRF AllowAny"),
    "/^regex/(?P<code>[a-z]+)/$": ("no", "no login check found"),
    "/admin/": ("yes", "admin_view"),
    "/admin/login/": ("unknown", "check in the view"),
    "/admin/logout/": ("yes", "admin_view"),
    "/admin/password_change/": ("yes", "admin_view"),
    "/admin/password_change/done/": ("yes", "admin_view"),
    "/admin/autocomplete/": ("yes", "admin_view"),
    "/admin/jsi18n/": ("yes", "admin_view"),
    "/admin/r/<path:content_type_id>/<path:object_id>/": ("yes", "admin_view"),
    "/admin/(?P<url>.*)$": ("yes", "admin_view"),
}


def test_static_classifies_the_login():
    """Decorators, mixins, dispatch, DRF and checks by hand, without any request."""
    summary, rows = audit("--static")
    assert {route: (row["login"], row["reason"]) for route, row in rows.items()} == LOGIN
    assert summary == {"mode": "static", "routes": 25, "login_no": 9, "login_unknown": 2, "with_dal_models": 3}
    assert rows["/anonymous/"]["view"] == "tests.audit_urls.anonymous_farms"
    assert rows["/api/farms/"]["view"] == "tests.audit_urls.FarmListAPIView"


def test_static_lists_the_declared_models():
    """In static mode the models are the DAL models declared by the view class."""
    summary, rows = audit("--static")
    assert rows["/farms/<int:pk>/"]["models"] == ["testapp.Farm"]
    assert rows["/farms/<int:pk>/login/"]["models"] == ["testapp.Farm"]
    assert rows["/api/farms/"]["models"] == ["testapp.Farm"]
    assert rows["/anonymous/"]["models"] == []
    assert "status" not in rows["/anonymous/"]


def test_probe_records_the_dal_models_touched(tenants):
    """The anonymous GET reads the open views and is stopped by the protected ones."""
    summary, rows = audit("--probe")
    assert {route: (row["login"], row["reason"]) for route, row in rows.items()} == LOGIN
    assert rows["/anonymous/"]["status"] == 200
    assert rows["/anonymous/"]["calls"] == [{"model": "testapp.Farm", "perm": "view", "in_run": False}]
    assert rows["/api/open/"]["models"] == ["testapp.Farm"]
    # the detail looks the object up: 404 with the pk 1 of the sample path, but the model is read
    assert rows["/farms/<int:pk>/"]["path"] == "/farms/1/"
    assert rows["/farms/<int:pk>/"]["models"] == ["testapp.Farm"]
    for route in ("/logged/", "/checked/", "/farms/<int:pk>/login/", "/decorated/", "/webix/", "/api/farms/"):
        assert rows[route]["models"] == [], route
        assert rows[route]["status"] in (302, 401, 403), route
    assert rows["/run/"]["calls"] == [{"model": "testapp.Farm", "perm": "view", "in_run": True}]
    assert summary["probed"] == 23
    assert summary["with_dal_models"] == 6


def test_probe_writes_nothing(tenants):
    """The transaction is read only and rolled back: the write fails and no row or session is left."""
    tenants_before = Tenant._base_manager.count()
    summary, rows = audit("--probe")
    assert rows["/writing/"]["status"] == 500
    assert "readonly" in rows["/writing/"]["error"]
    assert rows["/writing/"]["calls"] == [{"model": "testapp.Tenant", "perm": "add", "in_run": False}]
    assert Tenant._base_manager.count() == tenants_before
    assert not Tenant._base_manager.filter(name="written-by-a-get").exists()
    assert Session.objects.count() == 0
    # query_only is turned off after the probe
    Tenant._base_manager.create(name="after-the-probe")


def test_probe_refuses_the_network_and_restores_it():
    """Outbound connections fail during the probe; the socket functions are given back after."""
    connect = socket.socket.connect
    create_connection = socket.create_connection
    summary, rows = audit("--probe")
    assert rows["/network/"]["status"] == 500
    assert rows["/network/"]["error"].startswith("NetworkBlocked")
    assert socket.socket.connect is connect
    assert socket.create_connection is create_connection


def test_probe_skips_the_routes_without_a_sample_path():
    """A regex with groups gets no sample path and no request."""
    summary, rows = audit("--probe")
    row = rows["/^regex/(?P<code>[a-z]+)/$"]
    assert row["path"] is None
    assert row["status"] is None
    assert row["error"] == "not probed: no sample path"


def test_login_required_middleware(settings):
    """Under LoginRequiredMiddleware every view requires the login, but the ones marked login_not_required."""
    settings.MIDDLEWARE = [*settings.MIDDLEWARE, "django.contrib.auth.middleware.LoginRequiredMiddleware"]
    summary, rows = audit("--static")
    assert rows["/anonymous/"]["login"] == "yes"
    assert rows["/anonymous/"]["reason"] == "LoginRequiredMiddleware"
    assert rows["/public/"]["login"] == "no"


def test_table_lists_only_what_an_anonymous_reaches(tenants):
    """Without --all the table leaves out the routes that require the login and touch nothing."""
    stdout = StringIO()
    call_command("dal_audit_anonymous", "--probe", stdout=stdout)
    lines = stdout.getvalue().splitlines()
    assert lines[0].split() == ["ROUTE", "VIEW", "LOGIN", "REASON", "DAL", "MODELS", "STATUS", "ERROR"]
    routes = [line.split()[0] for line in lines[1:] if line.startswith("/")]
    assert "/anonymous/" in routes
    assert "/logged/" not in routes
    assert "/api/farms/" not in routes
    assert any("testapp.Farm:view (run)" in line for line in lines)
    assert lines[-1].startswith("mode: probe, routes: 25")


def test_prefix_limits_the_routes():
    """--prefix keeps only the routes that start with it."""
    summary, rows = audit("--static", "--prefix", "/api/")
    assert sorted(rows) == ["/api/farms/", "/api/open/"]


def test_probe_refused_without_a_read_only_transaction(monkeypatch):
    """On a database the command cannot make read only it sends no request."""
    monkeypatch.setattr(dal_audit_anonymous, "READ_ONLY_VENDORS", ("postgresql",))
    with pytest.raises(CommandError, match="read only transaction"):
        call_command("dal_audit_anonymous", "--probe", stdout=StringIO())


def test_a_mode_is_required():
    """Static or probe must be chosen."""
    with pytest.raises(CommandError):
        call_command("dal_audit_anonymous", stdout=StringIO())
