"""
Tests for the row filter built for a given user, along the paths of a scope.

Order is cashed by a tenant and can be carried out by another one: the default
paths show it to both, the ``accounts`` scope to the first only. Its manager
applies no filter by itself.
"""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ImproperlyConfigured
from django.db.models import Q
from tests.testapp.models import Farm, Node, Order, OrderRow, Tenant

pytestmark = pytest.mark.django_db


def names(queryset):
    """Sorted names of the distinct rows of the queryset."""
    return sorted(queryset.distinct().values_list("name", flat=True))


@pytest.fixture
def orders(tenants):
    """An order of each tenant, plus one of the north carried out by the south, each with a row."""
    for name, tenant, executor in (
        ("north-order", "north", None),
        ("south-order", "south", None),
        ("north-order-by-south", "north", "south"),
    ):
        order = Order.objects.create(name=name, tenant=tenants[tenant], executor=tenants.get(executor))
        OrderRow.objects.create(name="{}-row".format(name), order=order)


def test_manager_applies_no_filter_and_checks_no_permission(tenants, orders, as_user, make_user):
    as_user(make_user("nobody"))
    assert Order.objects.count() == 3
    assert Order.objects.filter(name="south-order").update(name="renamed") == 1
    assert Order.objects.filter(name="renamed").delete() == (2, {"testapp.OrderRow": 1, "testapp.Order": 1})


def test_for_user_follows_the_default_paths(tenants, orders):
    assert names(Order.objects.for_user(tenants["alice"])) == ["north-order", "north-order-by-south"]
    assert names(Order.objects.for_user(tenants["bob"])) == ["north-order-by-south", "south-order"]


def test_for_user_follows_the_paths_of_the_scope(tenants, orders):
    assert names(Order.objects.for_user(tenants["alice"], scope="accounts")) == ["north-order", "north-order-by-south"]
    assert names(Order.objects.for_user(tenants["bob"], scope="accounts")) == ["south-order"]


def test_for_user_is_chainable_on_the_queryset(tenants, orders):
    queryset = Order.objects.filter(name__startswith="north").for_user(tenants["bob"])
    assert names(queryset) == ["north-order-by-south"]


def test_for_user_ignores_the_user_of_the_context(tenants, orders, as_user):
    as_user(tenants["alice"])
    assert names(Order.objects.for_user(tenants["bob"], scope="accounts")) == ["south-order"]


def test_scope_is_passed_along_the_chain(tenants, orders):
    assert names(OrderRow.objects.for_user(tenants["bob"])) == ["north-order-by-south-row", "south-order-row"]
    assert names(OrderRow.objects.for_user(tenants["bob"], scope="accounts")) == ["south-order-row"]
    assert OrderRow.objects.get_user_filter(tenants["bob"], scope="accounts") == Q(
        order__tenant__members=tenants["bob"]
    )


def test_scope_the_model_does_not_name_keeps_relations_limit(tenants, orders):
    bob = tenants["bob"]
    assert Order.objects.get_relations_limit("other") == [("tenant", "executor")]
    assert Order.objects.get_user_filter(bob, scope="other") == Q(tenant__members=bob) | Q(executor__members=bob)


def test_explicit_relations_limit_overrides_the_scope(tenants):
    bob = tenants["bob"]
    assert Order.objects.get_user_filter(bob, relations_limit=["executor"]) == Q(executor__members=bob)
    assert Order.objects.get_user_filter(bob, relations_limit=[]) == Q()
    # the manager of the users has no row filter
    assert Order.objects.get_user_filter(bob, relations_limit=["author"]) == Q()


def test_own_filter_of_the_tenant(tenants):
    assert Tenant.objects.get_user_filter(tenants["alice"]) == Q(members=tenants["alice"])
    assert names(Tenant.objects.filter(Tenant.objects.get_user_filter(tenants["alice"]))) == ["north"]


def test_context_filter_is_available_for_a_given_user(tenants, as_user):
    as_user(tenants["alice"])
    assert Farm.objects.get_user_filter(tenants["bob"]) == Q(tenant__members=tenants["bob"])
    assert Farm.objects.get_filter() == Q(tenant__members=tenants["alice"])


def test_without_user_every_row_is_visible(tenants, orders):
    assert Order.objects.get_user_filter(None) == Q()
    assert Order.objects.for_user(None).count() == 3


def test_manager_that_filters_by_the_context_only_is_refused(tenants):
    with pytest.raises(ImproperlyConfigured, match="NodeManager overrides get_filter"):
        Node.objects.get_user_filter(tenants["alice"])


def test_scopes_are_a_meta_option():
    assert Order._meta.relations_limit_scopes == {"accounts": ["tenant"]}
    assert Order.objects.get_relations_limit("accounts") == ["tenant"]
    assert OrderRow.objects.get_relations_limit("accounts") == ["order"]
    assert Farm.objects.get_relations_limit() == ["tenant"]


@pytest.fixture
def closed(settings):
    """Turn on the closed user filter."""
    settings.DJANGO_DAL_USER_FILTER_CLOSED = True


def test_closed_filter_shows_no_row_without_user(tenants, orders, closed):
    assert Order.objects.for_user(None).count() == 0
    assert Order.objects.for_user(AnonymousUser()).count() == 0
    assert OrderRow.objects.for_user(None, scope="accounts").count() == 0
    assert Tenant.objects.get_user_filter(None) == Q(pk__in=[])


def test_closed_filter_keeps_the_rows_of_the_users_with_access(tenants, orders, closed):
    assert names(Order.objects.for_user(tenants["bob"])) == ["north-order-by-south", "south-order"]
    assert names(Order.objects.for_user(tenants["bob"], scope="accounts")) == ["south-order"]
    assert Order.objects.count() == 3


def test_closed_filter_refuses_the_users_the_tenant_manager_declares_without_access(
    tenants, orders, closed, monkeypatch
):
    monkeypatch.setattr(type(Tenant.objects), "has_user_access", lambda self, user: user == tenants["alice"])
    assert names(Order.objects.for_user(tenants["alice"])) == ["north-order", "north-order-by-south"]
    assert Order.objects.for_user(tenants["bob"]).count() == 0
    assert OrderRow.objects.for_user(tenants["bob"]).count() == 0
    assert Order.objects.get_user_filter(tenants["bob"]) == Q(tenant__pk__in=[]) | Q(executor__pk__in=[])


def test_user_access_is_not_asked_when_the_filter_is_open(tenants, orders, monkeypatch):
    monkeypatch.setattr(type(Tenant.objects), "has_user_access", lambda self, user: False)
    assert names(Order.objects.for_user(tenants["bob"], scope="accounts")) == ["south-order"]
    assert Order.objects.for_user(AnonymousUser()).count() == 3


def test_closed_filter_leaves_the_context_filter_open(tenants, closed):
    assert Farm.objects.count() == 4
    assert Farm.objects.get_filter() == Q()
