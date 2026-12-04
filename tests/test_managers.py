"""
Tests for the row filter and the model permissions of DALManager, DALQuerySet and DALModel.

Each relation shape ``relations_limit`` can follow is checked on the rows it
returns for two users of two tenants, then each write path on the permission it
asks for.
"""

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from tests.testapp.models import Document, Farm, Job, Legacy, LegacyLink, Note, Plot, Region, Tag, Tenant

from django_dal.managers import DALManager
from django_dal.utils import check_permission

pytestmark = pytest.mark.django_db


def get_user(username):
    """User read again from the database."""
    return User.objects.get(username=username)


def names(queryset):
    """Sorted names of the rows of the queryset."""
    return sorted(queryset.values_list("name", flat=True))


def test_without_user_every_row_is_visible(tenants):
    assert names(Farm.objects.all()) == ["north-farm1", "north-farm2", "south-farm1", "south-farm2"]


def test_foreign_key_relation_filters_by_tenant(tenants, as_user):
    as_user(tenants["alice"])
    assert names(Farm.objects.all()) == ["north-farm1", "north-farm2"]
    as_user(tenants["bob"])
    assert names(Farm.objects.filter(name__endswith="1")) == ["south-farm1"]


def test_chained_relation_filters_through_the_intermediate_model(tenants, as_user):
    as_user(tenants["bob"])
    assert names(Plot.objects.all()) == ["south-farm1-plot", "south-farm2-plot"]


def test_chained_filter_has_the_full_prefix(tenants, as_user):
    as_user(tenants["alice"])
    assert Plot.objects.get_filter() == Q(farm__tenant__members=tenants["alice"])


def test_nested_related_filter_gets_the_prefix_at_every_level(tenants, as_user, monkeypatch):
    nested = Q(members__isnull=False) & (Q(name="north") | Q(name="nowhere"))
    monkeypatch.setattr(Tenant.objects, "get_filter", lambda: nested)
    as_user(tenants["alice"])
    expected = Q(farm__tenant__members__isnull=False) & (
        Q(farm__tenant__name="north") | Q(farm__tenant__name="nowhere")
    )
    assert Plot.objects.get_filter(relations_limit=["farm__tenant"]) == expected


def test_many_to_many_relation_filters_by_tenant(tenants, as_user, make_user):
    shared = Tag._base_manager.create(name="shared")
    shared.tenants.add(tenants["north"], tenants["south"])
    Tag._base_manager.create(name="south-only").tenants.add(tenants["south"])
    Tag._base_manager.create(name="orphan")
    as_user(make_user("carl", perms=["testapp.view_tag"]))
    assert names(Tag.objects.all()) == []
    tenants["north"].members.add(get_user("carl"))
    assert names(Tag.objects.all()) == ["shared"]


def test_reverse_relation_filters_by_the_related_rows(tenants, as_user, make_user):
    hills = Region._base_manager.create(name="hills")
    Region._base_manager.create(name="coast")
    tenants["farms"]["north-farm1"].region = hills
    tenants["farms"]["north-farm1"].save()
    as_user(make_user("dora", perms=["testapp.view_region"]))
    tenants["north"].members.add(get_user("dora"))
    assert names(Region.objects.all()) == ["hills"]


def test_relation_to_a_manager_without_get_filter_does_not_filter(tenants, as_user, make_user):
    Document._base_manager.create(title="a", owner=tenants["alice"])
    Document._base_manager.create(title="b", owner=tenants["bob"])
    as_user(make_user("eve", perms=["testapp.view_document"]))
    assert Document.objects.count() == 2


def test_related_get_filter_that_is_not_a_q_is_ignored(make_user, as_user):
    LegacyLink._base_manager.create(legacy=Legacy.objects.create(name="old"))
    as_user(make_user("eve", perms=["testapp.view_legacylink"]))
    assert LegacyLink.objects.count() == 1


def test_relations_limit_that_is_not_a_list_is_ignored(tenants, as_user, make_user):
    Note._base_manager.create(text="north", tenant=tenants["north"])
    Note._base_manager.create(text="none")
    as_user(make_user("eve", perms=["testapp.view_note"]))
    assert Note.objects.count() == 2


def test_explicit_relations_limit_overrides_the_meta(tenants, as_user):
    as_user(tenants["alice"])
    assert Note.objects.get_filter(relations_limit=["tenant"]) == Q(tenant__members=tenants["alice"])
    assert Farm.objects.get_filter(relations_limit=[]) == Q()


def test_get_filter_of_a_manager_without_model_is_empty():
    assert DALManager().get_filter() == Q()


def test_ignore_filters_returns_every_row(tenants, as_user):
    as_user(tenants["alice"])
    assert Farm.objects.all(ignore_filters=True).count() == 4
    assert Farm.objects.get_queryset(ignore_filters=True).count() == 4


def test_all_on_a_manager_without_ignore_filters_argument(tenants, as_user):
    as_user(tenants["alice"])
    assert names(Farm.old_signature.all()) == ["north-farm1", "north-farm2"]


def test_get_by_pk_outside_the_filter_is_not_found(tenants, as_user):
    as_user(tenants["alice"])
    with pytest.raises(Farm.DoesNotExist):
        Farm.objects.get(pk=tenants["farms"]["south-farm1"].pk)


def test_reading_without_view_permission_is_denied(tenants, as_user, make_user):
    as_user(make_user("nobody"))
    with pytest.raises(PermissionDenied, match="permission testapp.view_farm, user nobody"):
        Farm.objects.all()


def test_superuser_reads_every_row_of_his_tenants(tenants, as_user, make_user):
    root = make_user("root", is_superuser=True)
    as_user(root)
    assert Farm.objects.count() == 0
    tenants["south"].members.add(root)
    assert names(Farm.objects.all()) == ["south-farm1", "south-farm2"]


def test_check_permission_without_model_does_nothing(make_user, as_user):
    as_user(make_user("nobody"))
    assert check_permission(None, "view") is None


def test_check_permission_accepts_an_instance(tenants, as_user):
    as_user(tenants["alice"])
    check_permission(tenants["farms"]["north-farm1"], "view")
    with pytest.raises(PermissionDenied):
        check_permission(tenants["farms"]["north-farm1"], "delete")


def test_queryset_update_needs_change_permission(tenants, as_user, make_user):
    as_user(tenants["alice"])
    with pytest.raises(PermissionDenied, match="testapp.change_farm"):
        Farm.objects.filter(name="north-farm1").update(name="x")

    as_user(make_user("editor", perms=["testapp.view_farm", "testapp.change_farm"]))
    tenants["north"].members.add(get_user("editor"))
    assert Farm.objects.update(name="renamed") == 2
    assert names(Farm._base_manager.all()) == ["renamed", "renamed", "south-farm1", "south-farm2"]


def test_queryset_delete_needs_delete_permission(tenants, as_user, make_user):
    as_user(tenants["alice"])
    with pytest.raises(PermissionDenied, match="testapp.delete_plot"):
        Plot.objects.all().delete()

    as_user(make_user("cleaner", perms=["testapp.view_plot", "testapp.delete_plot"]))
    tenants["south"].members.add(get_user("cleaner"))
    Plot.objects.all().delete()
    assert names(Plot._base_manager.all()) == ["north-farm1-plot", "north-farm2-plot"]


def test_bulk_create_needs_add_permission(tenants, as_user, make_user):
    north = tenants["north"]
    as_user(tenants["alice"])
    with pytest.raises(PermissionDenied, match="testapp.add_farm"):
        Farm.objects.bulk_create([Farm(name="new", tenant=north)])

    as_user(make_user("creator", perms=["testapp.view_farm", "testapp.add_farm"]))
    created = Farm.objects.bulk_create([Farm(name="new1", tenant=north), Farm(name="new2", tenant=north)])
    assert len(created) == 2
    assert Farm._base_manager.filter(name__startswith="new").count() == 2


def test_bulk_create_accepts_the_upsert_arguments(tenants):
    farm = Farm(pk=tenants["farms"]["north-farm1"].pk, name="upserted", tenant=tenants["north"])
    Farm.objects.bulk_create([farm], update_conflicts=True, update_fields=["name"], unique_fields=["id"])
    assert Farm._base_manager.get(pk=farm.pk).name == "upserted"
    Farm.objects.bulk_create([Farm(name="batch", tenant=tenants["north"])], 10, True)
    assert Farm._base_manager.filter(name="batch").count() == 1


def test_bulk_update_needs_change_permission_and_skips_hidden_rows(tenants, as_user, make_user):
    farm = tenants["farms"]["north-farm1"]
    farm.name = "bulk"
    as_user(tenants["alice"])
    with pytest.raises(PermissionDenied, match="testapp.change_farm"):
        Farm.objects.bulk_update([farm], ["name"])

    editor = as_user(make_user("editor", perms=["testapp.view_farm", "testapp.change_farm"]))
    assert Farm.objects.bulk_update([farm], ["name"]) == 0
    assert Farm._base_manager.get(pk=farm.pk).name == "north-farm1"

    tenants["north"].members.add(editor)
    assert Farm.objects.bulk_update([farm], ["name"]) == 1
    assert Farm._base_manager.get(pk=farm.pk).name == "bulk"


def test_update_or_create_creates_then_updates(tenants):
    north = tenants["north"]
    farm, created = Farm.objects.update_or_create(name="fresh", defaults={"tenant": north})
    assert created is True
    assert farm.tenant == north

    farm, created = Farm.objects.update_or_create(name="fresh", defaults={"tenant": lambda: tenants["south"]})
    assert created is False
    assert Farm._base_manager.get(name="fresh").tenant == tenants["south"]


def test_update_or_create_without_defaults_returns_the_existing_row(tenants):
    farm, created = Farm.objects.update_or_create(name="north-farm1")
    assert created is False
    assert farm == tenants["farms"]["north-farm1"]


def test_update_or_create_accepts_create_defaults(tenants):
    farm, created = Farm.objects.update_or_create(
        name="fresh", defaults={"tenant": tenants["south"]}, create_defaults={"tenant": tenants["north"]}
    )
    assert created is True
    assert farm.tenant == tenants["north"]


def test_update_or_create_updates_with_defaults_not_create_defaults(tenants):
    farm, created = Farm.objects.update_or_create(
        name="north-farm1", defaults={"tenant": tenants["south"]}, create_defaults={"tenant": tenants["north"]}
    )
    assert created is False
    assert farm.tenant == tenants["south"]


def test_update_or_create_does_not_see_rows_outside_the_filter(tenants, as_user, make_user):
    user = make_user("creator", perms=["testapp.view_farm", "testapp.add_farm"])
    tenants["north"].members.add(user)
    as_user(user)
    farm, created = Farm.objects.update_or_create(name="south-farm1", defaults={"tenant": tenants["north"]})
    assert created is True
    assert Farm._base_manager.filter(name="south-farm1").count() == 2


def test_save_new_row_needs_add_permission(tenants, as_user, make_user):
    as_user(tenants["alice"])
    with pytest.raises(PermissionDenied, match="testapp.add_farm"):
        Farm(name="new", tenant=tenants["north"]).save()

    as_user(make_user("creator", perms=["testapp.add_farm"]))
    Farm(name="new", tenant=tenants["north"]).save()
    assert Farm._base_manager.filter(name="new").exists()


def test_save_existing_row_needs_change_permission(tenants, as_user, make_user):
    farm = tenants["farms"]["south-farm1"]
    farm.name = "changed"
    as_user(tenants["alice"])
    with pytest.raises(PermissionDenied, match="testapp.change_farm"):
        farm.save()

    as_user(make_user("editor", perms=["testapp.change_farm"]))
    farm.save(update_fields=["name"])
    assert Farm._base_manager.get(pk=farm.pk).name == "changed"


def test_save_ignores_the_row_filter(tenants, as_user, make_user):
    as_user(make_user("editor", perms=["testapp.change_farm"]))
    farm = tenants["farms"]["south-farm1"]
    farm.name = "outside"
    farm.save()
    assert Farm._base_manager.get(pk=farm.pk).name == "outside"


def test_delete_row_needs_delete_permission(tenants, as_user, make_user):
    farm = tenants["farms"]["south-farm2"]
    as_user(tenants["alice"])
    with pytest.raises(PermissionDenied, match="testapp.delete_farm"):
        farm.delete()

    as_user(make_user("cleaner", perms=["testapp.delete_farm", "testapp.delete_plot"]))
    farm.delete()
    assert not Farm._base_manager.filter(name="south-farm2").exists()


def test_delete_returns_the_deleted_counts(tenants):
    deleted = tenants["farms"]["south-farm2"].delete()
    assert deleted == (2, {"testapp.Plot": 1, "testapp.Farm": 1})


def test_relations_limit_is_a_meta_option():
    assert Farm._meta.relations_limit == ["tenant"]
    assert Tenant._meta.relations_limit == []


@pytest.fixture
def jobs(tenants):
    """A job of each tenant, plus one of the north done by the south."""
    Job._base_manager.create(name="north-job", tenant=tenants["north"])
    Job._base_manager.create(name="south-job", tenant=tenants["south"])
    Job._base_manager.create(name="north-job-by-south", tenant=tenants["north"], executor=tenants["south"])


def test_alternative_paths_are_joined_with_or(tenants, jobs, as_user, make_user):
    anna = as_user(make_user("anna", perms=["testapp.view_job"]))
    tenants["north"].members.add(anna)
    # the members are a many to many: the OR of two joins repeats the rows, as any filter on a to-many relation
    assert names(Job.objects.distinct()) == ["north-job", "north-job-by-south"]
    bruno = as_user(make_user("bruno", perms=["testapp.view_job"]))
    tenants["south"].members.add(bruno)
    assert names(Job.objects.distinct()) == ["north-job-by-south", "south-job"]
    assert Job.objects.get_filter() == Q(tenant__members=bruno) | Q(executor__members=bruno)


def test_alternative_paths_without_user_show_every_row(jobs):
    assert Job.objects.get_filter() == Q()
    assert Job.objects.count() == 3


def test_alternative_paths_are_joined_with_and_to_the_other_paths(tenants, jobs, as_user):
    alice = as_user(tenants["alice"])
    expected = Q(executor__members=alice) & (Q(tenant__members=alice) | Q(executor__members=alice))
    assert Job.objects.get_filter(relations_limit=["executor", ["tenant", "executor"]]) == expected
    assert Job.objects.get_filter(relations_limit=[("tenant",)]) == Q(tenant__members=alice)
    assert Job.objects.get_filter(relations_limit=[()]) == Q()


def test_alternative_path_without_filter_leaves_the_group_unfiltered(tenants, jobs, as_user):
    as_user(tenants["alice"])
    # the manager of the users has no get_filter: through author every job is visible
    assert Job.objects.get_filter(relations_limit=[("tenant", "author")]) == Q()
    assert Job.objects.get_filter(relations_limit=[("author", "tenant")]) == Q()
