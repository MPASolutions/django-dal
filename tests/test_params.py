"""
Tests for the context params container and the cxpr proxy.

The container is what every row filter reads, so each way a value gets in
(set, set_post, run, JSON) and out (attribute, get, checksum, JSON) is pinned.
"""

import json
from hashlib import md5

import pytest
from django.contrib.auth.models import AnonymousUser, Group, User
from django.test import override_settings
from django.utils.functional import SimpleLazyObject
from tests.testapp.models import Tenant
from tests.testapp.params import ProjectContextParams

import django_dal.params
from django_dal.params import ContextParam, ContextParams, cxpr, get_context_params


class TwoUsersContextParams(ContextParams):
    """Two params of User type, as with impersonation."""

    params = [
        ContextParam("user", User, "Current user"),
        ContextParam("impersonator", User, "Who is impersonating"),
    ]


class EitherUserContextParams(ContextParams):
    """User param typed with a tuple of classes, as ContextParam documents."""

    params = [
        ContextParam("user", (User, AnonymousUser), "Current user, possibly anonymous"),
    ]


class ListTypeContextParams(ContextParams):
    """Params typed with a list of classes."""

    params = [
        ContextParam("user", [User, AnonymousUser], "Current user, possibly anonymous"),
        ContextParam("anno", [int, str], "Working year"),
    ]


class DateContextParams(ContextParams):
    """Param accepting any value."""

    params = [
        ContextParam("day", object, "Any value"),
    ]


def test_get_context_params_builds_the_class_in_settings_once():
    first = get_context_params()
    assert type(first) is ProjectContextParams
    assert get_context_params() is first


def test_get_context_params_without_setting_falls_back_to_the_base_class(monkeypatch):
    monkeypatch.setattr(django_dal.params, "context_params", None)
    with override_settings():
        from django.conf import settings

        del settings.CONTEXT_PARAMS
        params = get_context_params()
    assert type(params) is ContextParams
    assert params.get() == {}


def test_defaults_are_the_declared_ones_until_cleared():
    params = ProjectContextParams()
    assert params.anno == 2026
    assert params.user is None


def test_unknown_param_reads_as_attribute_error():
    with pytest.raises(AttributeError):
        get_context_params().cantina


def test_attribute_assignment_on_the_container_sets_the_context_var():
    params = get_context_params()
    params.anno = 2030
    assert cxpr.anno == 2030


@pytest.mark.django_db
def test_set_replaces_every_value(make_user):
    user = make_user("anna")
    params = get_context_params()
    params.set({"anno": 2024})
    params.set({"user": user})
    assert params.get() == {"user": user, "group": None, "tenant": None, "anno": None}


def test_set_post_keeps_the_values_already_set():
    params = get_context_params()
    params.set({"anno": 2024})
    params.set_post({"group": None})
    assert params.anno == 2024


def test_set_unknown_param_raises():
    with pytest.raises(Exception, match="Param cantina does not exist in ContextParams"):
        get_context_params().set({"cantina": 1})


def test_set_wrong_type_raises():
    with pytest.raises(Exception, match="Trying to set ContextParam anno to value x"):
        get_context_params().set({"anno": "x"})


@pytest.mark.django_db
def test_set_unwraps_an_evaluated_lazy_object(make_user):
    user = make_user("anna")
    lazy = SimpleLazyObject(lambda: user)
    assert lazy.username == "anna"
    get_context_params().set({"user": lazy})
    assert type(cxpr.user) is User
    assert cxpr.user == user


@pytest.mark.django_db
def test_set_unwraps_a_lazy_object_not_yet_evaluated(make_user):
    user = make_user("anna")
    get_context_params().set({"user": SimpleLazyObject(lambda: user)})
    assert cxpr.user == user


def test_set_defaults_restores_the_declared_values():
    params = get_context_params()
    params.set({"anno": 2020})
    params.set_defaults()
    assert params.get() == {"user": None, "group": None, "tenant": None, "anno": 2026}


def test_set_to_none_clears_every_value():
    params = get_context_params()
    params.set_defaults()
    params.set_to_none()
    assert params.anno is None


def test_base_class_reads_nothing_from_the_request(rf):
    params = ContextParams()
    request = rf.post("/", {"anno": "2020"})
    params.set_from_request(request)
    params.set_from_request_post(request)
    assert params.get_from_request(request) == {}
    assert params.get_from_request_post(request) == {}


@pytest.mark.django_db
def test_get_user_returns_the_user_param(make_user):
    user = make_user("anna")
    get_context_params().set({"user": user})
    assert get_context_params().get_user() == user


def test_get_user_without_user_is_anonymous():
    assert isinstance(get_context_params().get_user(), AnonymousUser)


@pytest.mark.django_db
def test_get_user_with_two_user_params_set_raises(make_user):
    params = TwoUsersContextParams()
    params.set({"user": make_user("anna"), "impersonator": make_user("root")})
    with pytest.raises(Exception, match="multiple User params"):
        params.get_user()


@pytest.mark.django_db
def test_get_user_with_one_of_two_user_params_set(make_user):
    params = TwoUsersContextParams()
    params.set({"impersonator": make_user("root")})
    assert params.get_user().username == "root"


def test_get_user_with_a_tuple_type_param():
    params = EitherUserContextParams()
    params.set({"user": AnonymousUser()})
    assert isinstance(params.get_user(), AnonymousUser)


@pytest.mark.django_db
def test_list_and_tuple_types_in_set_get_user_and_json(make_user):
    user = make_user("anna")
    params = ListTypeContextParams()
    params.set({"user": AnonymousUser(), "anno": "2024"})
    assert isinstance(params.get_user(), AnonymousUser)
    with pytest.raises(Exception, match="does not match param type"):
        params.set({"anno": 2024.5})

    params.set({"user": user, "anno": 2024})
    json_str = params.get_values_json_str()
    params.set_to_none()
    params.set_values_json_str(json_str)
    assert params.get() == {"user": user, "anno": 2024}

    either = EitherUserContextParams()
    either.set_values_json_str(json_str.replace(', {"name": "anno", "value": 2024}', ""))
    assert either.get_user() == user


def test_get_user_group_of_no_user():
    assert ContextParams.get_user_group(None) is None


@pytest.mark.django_db
def test_get_user_group_by_number_of_groups(make_user):
    assert ContextParams.get_user_group(make_user("nogroup")) is None
    assert ContextParams.get_user_group(make_user("one", groups=["cantina"])).name == "cantina"
    with pytest.raises(Exception, match="User two in more groups"):
        ContextParams.get_user_group(make_user("two", groups=["cantina", "consorzio"]))


@pytest.mark.django_db
def test_run_sets_the_params_only_inside_the_call(make_user):
    anna = make_user("anna")
    tenant = Tenant._base_manager.create(name="north")
    params = get_context_params()
    params.set({"user": anna, "tenant": tenant, "anno": 2024})

    seen = params.run({"anno": 2030}, lambda suffix: (cxpr.user, cxpr.tenant, cxpr.anno, suffix), suffix="!")

    assert seen == (None, tenant, 2030, "!")
    assert params.get() == {"user": anna, "group": None, "tenant": tenant, "anno": 2024}


@pytest.mark.django_db
def test_run_lets_the_given_params_win_over_keep_on_switch():
    north = Tenant._base_manager.create(name="north")
    south = Tenant._base_manager.create(name="south")
    params = get_context_params()
    params.set({"tenant": north})
    assert params.run({"tenant": south}, lambda: cxpr.tenant) == south


@pytest.mark.django_db
def test_str_repr_and_describe(make_user):
    params = get_context_params()
    params.set({"user": make_user("anna"), "anno": 2024})
    expected = "ProjectContextParams(user=anna, group=None, tenant=None, anno=2024)"
    assert str(params) == expected
    assert repr(params) == expected
    assert params.describe().splitlines() == [
        "user: anna (Current user, type=<class 'django.contrib.auth.models.User'>, default=None)",
        "group: None (Current group, type=<class 'django.contrib.auth.models.Group'>, default=None)",
        "tenant: None (Active tenant, type=<class 'tests.testapp.models.Tenant'>, default=None)",
        "anno: 2024 (Working year, type=<class 'int'>, default=2026)",
    ]


@pytest.mark.django_db
def test_checksum_hashes_primary_keys_and_scalars(make_user):
    user = make_user("anna")
    params = get_context_params()
    params.set({"user": user, "anno": 2024})
    expected = md5("".join([str(user.pk), "None", "None", "2024"]).encode("utf-8")).hexdigest()
    assert params.get_checksum() == expected


def test_checksum_of_an_unsupported_type_raises():
    params = DateContextParams()
    params.set({"day": [1]})
    with pytest.raises(Exception, match="Cxpr checksum unsupported type: <class 'list'>"):
        params.get_checksum()


@pytest.mark.django_db
def test_json_round_trip_reloads_the_model_instances(make_user):
    user = make_user("anna")
    group = Group.objects.create(name="cantina")
    params = get_context_params()
    params.set({"user": user, "group": group, "anno": 2024})

    json_str = params.get_values_json_str()
    assert json.loads(json_str) == [
        {"name": "user", "value": user.pk},
        {"name": "group", "value": group.pk},
        {"name": "tenant", "value": None},
        {"name": "anno", "value": 2024},
    ]

    params.set_to_none()
    params.set_values_json_str(json_str)
    assert params.get() == {"user": user, "group": group, "tenant": None, "anno": 2024}


def test_get_class_path_and_get_class():
    assert ContextParams.get_class_path(int) == "int"
    path = ContextParams.get_class_path(ProjectContextParams)
    assert path == "tests.testapp.params.ProjectContextParams"
    assert ContextParams.get_class(path) is ProjectContextParams


def test_cxpr_proxy_reads_the_current_container():
    get_context_params().set({"anno": 2031})
    assert cxpr.anno == 2031
    assert str(cxpr) == "[('user', None), ('group', None), ('tenant', None), ('anno', 2031)]"


@pytest.mark.django_db
def test_assignment_through_cxpr_proxy_reaches_the_context(make_user):
    user = make_user("anna")
    cxpr.user = user
    assert get_context_params().user == user
    get_context_params().set_to_none()
    assert cxpr.user is None
    assert "user" not in cxpr.__dict__
