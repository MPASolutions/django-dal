from django.apps import AppConfig, apps
from django.conf import settings
from django.core import checks
from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.db.models import QuerySet
from django.urls import URLResolver, get_resolver

from django_dal.managers import DALManager
from django_dal.mixins import DALFilterMixin
from django_dal.mptt_managers import DALTreeManager

try:
    from rest_framework.generics import GenericAPIView
except ImportError:
    # without rest_framework there are no API views to check
    GenericAPIView = None


@checks.register(checks.Tags.security)
def check_class_querysets(app_configs: list[AppConfig] | None, **kwargs) -> list[checks.CheckMessage]:
    """
    Warn on the routed DRF views whose class ``queryset`` comes from a DAL model.

    DALManager and DALTreeManager apply the row filter in ``get_queryset``: a ``queryset`` set on the
    class is filtered once, at import, without a user in the context, so the filter is empty.
    GenericAPIView.get_queryset only clones it at every request and the view shows the rows of every
    tenant. Empty querysets (``.none()``) and views that override ``get_queryset`` are skipped.
    """
    if GenericAPIView is None:
        return []

    view_classes = set()
    patterns = list(get_resolver().url_patterns)
    while patterns:
        pattern = patterns.pop()
        if isinstance(pattern, URLResolver):
            patterns.extend(pattern.url_patterns)
            continue
        # DRF as_view() keeps the view class on the callback
        view_class = getattr(pattern.callback, "cls", None)
        if isinstance(view_class, type) and issubclass(view_class, GenericAPIView):
            view_classes.add(view_class)

    errors = []
    for view_class in sorted(view_classes, key=lambda cls: f"{cls.__module__}.{cls.__qualname__}"):
        queryset = view_class.queryset
        if not isinstance(queryset, QuerySet) or queryset.query.is_empty():
            continue
        if view_class.get_queryset is not GenericAPIView.get_queryset:
            continue
        if not isinstance(queryset.model._default_manager, (DALManager, DALTreeManager)):
            continue
        errors.append(
            checks.Warning(
                f"{view_class.__module__}.{view_class.__qualname__} sets a class queryset on the DAL model "
                f"{queryset.model._meta.label}: its row filter was applied at import, without a user, "
                "so the view exposes the rows of every tenant.",
                hint=f"Set queryset = {queryset.model.__name__}.objects.none() and override get_queryset().",
                obj=view_class,
                id="django_dal.W001",
            )
        )
    return errors


def has_empty_filter(manager: models.Manager, seen: frozenset = frozenset()) -> bool:
    """
    True when the ``get_filter`` of the manager is structurally empty.

    It follows ``Meta.relations_limit`` as DALFilterMixin.get_filter does, without running any query. A
    ``get_filter`` overridden by the manager is taken as a filter, since what it returns depends on the
    context.
    """
    get_filter = getattr(type(manager), "get_filter", None)
    if not callable(get_filter):
        return True
    if get_filter is not DALFilterMixin.get_filter:
        return False

    model = manager.model
    relations_limit = getattr(model._meta, "relations_limit", None)
    if model in seen or not isinstance(relations_limit, list):
        return True
    for relation_limit in relations_limit:
        try:
            related_model = manager._get_model(model, relation_limit)
        except FieldDoesNotExist:
            continue
        related_manager = getattr(related_model, "objects", None)
        if related_manager is not None and not has_empty_filter(related_manager, seen | {model}):
            return False
    return True


@checks.register(checks.Tags.security)
def check_tenant_models(app_configs: list[AppConfig] | None, **kwargs) -> list[checks.CheckMessage]:
    """
    Warn on the models with a foreign key to a tenant model and a row filter that is structurally empty.

    The tenant models are the labels of ``DJANGO_DAL_TENANT_MODELS``: without it the check does nothing. The
    approved labels of ``DJANGO_DAL_UNFILTERED_MODELS`` are skipped.
    """
    tenant_labels = getattr(settings, "DJANGO_DAL_TENANT_MODELS", [])
    if not tenant_labels:
        return []

    errors = []
    tenant_models = []
    for label in tenant_labels:
        try:
            tenant_models.append(apps.get_model(label))
        except (LookupError, ValueError):
            errors.append(
                checks.Warning(
                    f"DJANGO_DAL_TENANT_MODELS names {label}, which is not an installed model.",
                    id="django_dal.W002",
                )
            )

    unfiltered_labels = getattr(settings, "DJANGO_DAL_UNFILTERED_MODELS", [])
    if app_configs is None:
        models_list = apps.get_models()
    else:
        models_list = [model for app_config in app_configs for model in app_config.get_models()]

    for model in sorted(models_list, key=lambda model: model._meta.label):
        if model._meta.label in unfiltered_labels:
            continue
        fields = [
            field
            for field in model._meta.get_fields()
            if isinstance(field, models.ForeignKey) and field.related_model in tenant_models
        ]
        if not fields:
            continue
        manager = model._default_manager
        if isinstance(manager, DALFilterMixin) and not has_empty_filter(manager):
            continue
        errors.append(
            checks.Warning(
                f"{model._meta.label} has a foreign key to a tenant model "
                f"({', '.join(f'{field.name} -> {field.related_model._meta.label}' for field in fields)}) "
                f"but its default manager {type(manager).__name__} applies no row filter, "
                "so every user sees the rows of every tenant.",
                hint="Filter it with a DAL default manager through Meta.relations_limit, or with a get_filter() "
                "of its own to keep the rows of a nullable foreign key, or add it to DJANGO_DAL_UNFILTERED_MODELS.",
                obj=model,
                id="django_dal.W002",
            )
        )
    return errors
