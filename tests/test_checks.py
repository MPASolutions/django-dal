"""System checks on the class querysets of the DRF views and on the models of the tenants."""

from io import StringIO

import pytest
from django.apps import apps
from django.core.management import call_command

from django_dal import checks


@pytest.fixture
def drf_urls(settings):
    """Route the DRF views of tests.drf_urls."""
    settings.ROOT_URLCONF = "tests.drf_urls"


def test_class_queryset_on_dal_model_is_warned(drf_urls):
    """Only the routed views with a filled class queryset of a DAL model, once each."""
    messages = checks.check_class_querysets(None)
    assert [message.id for message in messages] == ["django_dal.W001", "django_dal.W001"]
    assert [message.obj.__qualname__ for message in messages] == ["FarmClassQuerysetView", "NodeClassQuerysetView"]
    assert "testapp.Farm" in messages[0].msg
    assert messages[0].hint == "Set queryset = Farm.objects.none() and override get_queryset()."


def test_no_warning_on_the_default_urls():
    """The urls of the suite route no DRF view."""
    assert checks.check_class_querysets(None) == []


def test_no_warning_without_rest_framework(drf_urls, monkeypatch):
    """Without rest_framework the check does nothing."""
    monkeypatch.setattr(checks, "GenericAPIView", None)
    assert checks.check_class_querysets(None) == []


def test_registered_in_the_system_checks(drf_urls):
    """manage.py check runs it with the security tag."""
    stderr = StringIO()
    call_command("check", tag=["security"], stderr=stderr)
    assert stderr.getvalue().count("django_dal.W001") == 2


def test_silenced_by_setting(drf_urls, settings):
    """SILENCED_SYSTEM_CHECKS turns it off."""
    settings.SILENCED_SYSTEM_CHECKS = ["django_dal.W001"]
    stderr = StringIO()
    call_command("check", tag=["security"], stderr=stderr)
    assert "django_dal.W001" not in stderr.getvalue()


@pytest.fixture
def tenant_models(settings):
    """Declare Tenant as the tenant model."""
    settings.DJANGO_DAL_TENANT_MODELS = ["testapp.Tenant"]


def unfiltered_labels(messages):
    """Labels of the models reported by the tenant check."""
    return [message.obj._meta.label for message in messages if message.id == "django_dal.W002"]


def test_no_warning_without_tenant_models():
    """Without DJANGO_DAL_TENANT_MODELS the check does nothing."""
    assert checks.check_tenant_models(None) == []


def test_unfiltered_tenant_models_are_warned(tenant_models):
    """Only the models with a foreign key to the tenant and an empty row filter."""
    messages = checks.check_tenant_models(None)
    # Contract loops on itself, Ledger is outside the DAL, Note has relations_limit as a string. The default
    # manager of LimitedNode and of the children of Node is the TreeManager that mptt adds. Farm and Node are
    # filtered, Tag has a many to many only
    assert unfiltered_labels(messages) == [
        "testapp.Contract",
        "testapp.Ledger",
        "testapp.LimitedNode",
        "testapp.Note",
        "testapp.ProxyNode",
        "testapp.SpecialNode",
    ]
    assert "TreeManager" in messages[2].msg
    assert "testapp.Tenant" in messages[0].msg
    assert "DJANGO_DAL_UNFILTERED_MODELS" in messages[0].hint


def test_relation_to_a_tenant_without_row_filter_does_not_filter(settings):
    """relations_limit toward a tenant whose manager has no get_filter leaves the filter empty."""
    settings.DJANGO_DAL_TENANT_MODELS = ["testapp.Tenant", "auth.User"]
    messages = checks.check_tenant_models(None)
    assert "testapp.Document" in unfiltered_labels(messages)
    assert "testapp.Farm" not in unfiltered_labels(messages)


def test_unfiltered_models_setting_is_skipped(tenant_models, settings):
    """The approved models of DJANGO_DAL_UNFILTERED_MODELS are not reported."""
    settings.DJANGO_DAL_UNFILTERED_MODELS = ["testapp.Ledger", "testapp.LimitedNode", "testapp.Note"]
    assert unfiltered_labels(checks.check_tenant_models(None)) == [
        "testapp.Contract",
        "testapp.ProxyNode",
        "testapp.SpecialNode",
    ]


def test_only_the_models_of_the_app_configs(tenant_models):
    """manage.py check <app_label> limits the check to the models of that app."""
    assert checks.check_tenant_models([apps.get_app_config("auth")]) == []


def test_unknown_tenant_model_is_warned(settings):
    """A label that matches no model is reported, instead of turning the check off."""
    settings.DJANGO_DAL_TENANT_MODELS = ["testapp.Missing"]
    messages = checks.check_tenant_models(None)
    assert [message.id for message in messages] == ["django_dal.W002"]
    assert "testapp.Missing" in messages[0].msg


def test_tenant_check_registered_in_the_system_checks(tenant_models):
    """manage.py check runs it with the security tag."""
    stderr = StringIO()
    call_command("check", tag=["security"], stderr=stderr)
    assert stderr.getvalue().count("testapp.Contract: (django_dal.W002)") == 1


def test_alternative_paths_filter_only_when_every_path_does(tenant_models, monkeypatch):
    """A group of alternative paths with a path that reaches no row filter is an empty filter."""
    job = apps.get_model("testapp.Job")
    assert "testapp.Job" not in unfiltered_labels(checks.check_tenant_models(None))
    monkeypatch.setattr(job._meta, "relations_limit", [("tenant", "author")])
    assert "testapp.Job" in unfiltered_labels(checks.check_tenant_models(None))
    monkeypatch.setattr(job._meta, "relations_limit", [()])
    assert "testapp.Job" in unfiltered_labels(checks.check_tenant_models(None))
    monkeypatch.setattr(job._meta, "relations_limit", [("tenant", "missing")])
    assert "testapp.Job" in unfiltered_labels(checks.check_tenant_models(None))


def test_user_manager_with_paths_to_the_tenant_is_not_warned(tenant_models):
    """Order is filtered on request along paths that reach the own filter of the tenant, in every scope."""
    assert "testapp.Order" not in unfiltered_labels(checks.check_tenant_models(None))


def test_user_manager_without_paths_is_warned(tenant_models, monkeypatch):
    """A model filtered on request that declares no path to the tenant is reported."""
    order = apps.get_model("testapp.Order")
    monkeypatch.setattr(order._meta, "relations_limit", [])
    messages = [message for message in checks.check_tenant_models(None) if message.obj is order]
    assert [message.id for message in messages] == ["django_dal.W002"]
    assert "DALUserManager reaches no row filter for a given user along the default paths," in messages[0].msg
    assert "tenant -> testapp.Tenant, executor -> testapp.Tenant" in messages[0].msg
    assert "Meta.relations_limit_scopes" in messages[0].hint


def test_user_manager_with_an_empty_scope_is_warned(tenant_models, monkeypatch):
    """Every declared scope must reach a filter, not the default paths only."""
    order = apps.get_model("testapp.Order")
    monkeypatch.setattr(order._meta, "relations_limit_scopes", {"accounts": ["tenant"], "audit": ["author"]})
    messages = [message for message in checks.check_tenant_models(None) if message.obj is order]
    assert len(messages) == 1
    assert "along the scope audit," in messages[0].msg


def test_user_manager_toward_a_context_only_filter_is_warned(tenant_models, monkeypatch):
    """A tenant manager that filters by the context only gives no filter for a given user."""
    tenant = apps.get_model("testapp.Tenant")
    monkeypatch.delattr(type(tenant.objects), "get_own_filter")
    labels = unfiltered_labels(checks.check_tenant_models(None))
    assert "testapp.Order" in labels
    assert "testapp.Farm" not in labels


def test_user_manager_with_paths_from_get_relations_limit_is_not_warned(tenant_models, monkeypatch):
    """The paths are read from get_relations_limit, which a project can override instead of using the Meta."""
    order = apps.get_model("testapp.Order")
    monkeypatch.setattr(order._meta, "relations_limit", [])
    monkeypatch.setattr(order._meta, "relations_limit_scopes", None)
    assert "testapp.Order" in unfiltered_labels(checks.check_tenant_models(None))
    monkeypatch.setattr(type(order.objects), "get_relations_limit", lambda self, scope=None: ["tenant"])
    assert "testapp.Order" not in unfiltered_labels(checks.check_tenant_models(None))
