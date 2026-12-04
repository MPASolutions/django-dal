from inspect import signature
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models
from django.db.models import Q
from django.db.models.fields.related import ForeignObjectRel

if TYPE_CHECKING:
    # the managers are imported while the models load: the user classes are needed by the type hints only
    from django.contrib.auth.models import AbstractBaseUser, AnonymousUser

# Add the `relations_limit` and `relations_limit_scopes` attributes to Meta class
for name in ("relations_limit", "relations_limit_scopes"):
    if name not in models.options.DEFAULT_NAMES:
        models.options.DEFAULT_NAMES += (name,)


class DALFilterMixin:
    """
    Row filter built along ``Meta.relations_limit``, shared by the managers of the package.

    The filters of the paths of the list are joined with AND. A list or a tuple inside the list is a group of
    alternative paths, joined with OR: ``["farm", ("tenant", "executor")]`` keeps the rows of a visible farm
    whose tenant or executor is visible.

    ``get_filter`` builds the filter for the user of the context, ``get_user_filter`` for a user given by the
    caller and along the paths of a scope: ``Meta.relations_limit_scopes`` maps the name of a scope to the
    paths it follows instead of ``Meta.relations_limit``. Only the second one can be closed by default, with
    ``DJANGO_DAL_USER_FILTER_CLOSED``: the context has no user in commands, tasks and migrations.
    """

    def all(self, ignore_filters: bool = False) -> models.QuerySet:
        """Queryset of the manager, with ``ignore_filters`` passed on only if ``get_queryset`` accepts it."""
        if signature(self.get_queryset).parameters.get("ignore_filters", None) is not None:
            return self.get_queryset(ignore_filters=ignore_filters)
        return self.get_queryset()

    def _add_prefix(self, qset, prefix):
        # Recursive add prefix
        if isinstance(qset, Q) and hasattr(qset, "children"):
            self._add_prefix(qset.children, prefix)
        # Add prefix
        elif isinstance(qset, list):
            for idx, q in enumerate(qset):
                if isinstance(q, tuple):
                    qset[idx] = ("{}__{}".format(prefix, q[0]), q[1])
                elif isinstance(q, Q) and hasattr(q, "children"):
                    self._add_prefix(q.children, prefix)

    def _get_model(self, model, fields):
        split_fields = fields.split("__")
        field = model._meta.get_field(split_fields[0])
        if issubclass(type(field), models.ForeignKey):
            model = field.remote_field.get_related_field().model
        elif issubclass(type(field), ForeignObjectRel):
            model = field.related_model
        elif issubclass(type(field), models.ManyToManyField):
            model = field.remote_field.get_related_field().model
        if len(split_fields) > 1:
            return self._get_model(model, "__".join(split_fields[1:]))
        return model

    def get_relations_limit(self, scope: str | None = None) -> list | None:
        """
        Paths the row filter follows: ``Meta.relations_limit``, or the ones ``Meta.relations_limit_scopes``
        gives to the scope. A model that does not name the scope keeps its ``relations_limit``, so a scope
        is declared only where its paths differ. None when the model declares no list.
        """
        scopes = getattr(self.model._meta, "relations_limit_scopes", None)
        if scope is not None and isinstance(scopes, dict) and scope in scopes:
            return scopes[scope]
        relations_limit = getattr(self.model._meta, "relations_limit", None)
        if isinstance(relations_limit, list):
            return relations_limit
        return None

    def get_filter(self, relations_limit=None):
        if self.model is None:
            return Q()
        if relations_limit is None:
            relations_limit = self.get_relations_limit()
        if relations_limit is None:
            return Q()
        return self._get_relations_filter(relations_limit, "get_filter")

    def get_own_filter(
        self,
        user: "AbstractBaseUser | AnonymousUser | None",
        scope: str | None = None,
    ) -> Q:
        """
        Rows of this very model the user sees, whatever its relations say: the hook of ``get_user_filter``
        a tenant model overrides. An empty Q is every row.
        """
        return Q()

    def has_user_access(self, user: "AbstractBaseUser | AnonymousUser | None") -> bool:
        """
        False for the users that see no row when ``DJANGO_DAL_USER_FILTER_CLOSED`` is on: the missing and the
        anonymous ones. A project overrides it to refuse other users, as the ones without a role.
        """
        return user is not None and user.is_authenticated

    def get_user_filter(
        self,
        user: "AbstractBaseUser | AnonymousUser | None",
        scope: str | None = None,
        relations_limit: list | None = None,
    ) -> Q:
        """
        Row filter for the user given by the caller, instead of the one of the context.

        It joins ``get_own_filter`` with the user filters of the models the paths of the scope lead to. A
        manager that overrides ``get_filter`` only would filter by the user of the context: it is refused
        instead of being trusted with another user.

        With ``DJANGO_DAL_USER_FILTER_CLOSED`` the users without access (``has_user_access``) see no row.
        Without the setting a missing user is left to ``get_own_filter``, as the context filter does.
        """
        if self.model is None:
            return Q()
        manager_class = type(self)
        if (
            manager_class.get_filter is not DALFilterMixin.get_filter
            and manager_class.get_own_filter is DALFilterMixin.get_own_filter
        ):
            raise ImproperlyConfigured(
                f"{manager_class.__name__} overrides get_filter(), which reads the user of the context: "
                f"override get_own_filter() too, to filter {self.model._meta.label} for a given user."
            )
        if getattr(settings, "DJANGO_DAL_USER_FILTER_CLOSED", False) and not self.has_user_access(user):
            # matches no row, and still does with the prefix of the path that leads here
            return Q(pk__in=[])
        qsets = self.get_own_filter(user, scope=scope)
        if relations_limit is None:
            relations_limit = self.get_relations_limit(scope)
        if relations_limit is None:
            return qsets
        return qsets & self._get_relations_filter(relations_limit, "get_user_filter", user=user, scope=scope)

    def _get_relations_filter(
        self,
        relations_limit: list,
        method: str,
        **kwargs,
    ) -> Q:
        """Filters of the paths joined with AND, each one read from ``method`` of the related manager."""
        qsets = Q()
        for relation_limit in relations_limit:
            if isinstance(relation_limit, (list, tuple)):
                qsets &= self._get_alternatives_filter(relation_limit, method, **kwargs)
                continue
            filters = self._get_related_filter(relation_limit, method, **kwargs)
            if filters is not None:
                qsets &= filters
        return qsets

    def _get_related_filter(
        self,
        relation_limit: str,
        method: str,
        **kwargs,
    ) -> Q | None:
        """Row filter of the model ``relation_limit`` leads to, with the path as prefix. None when it has none."""
        model = self._get_model(self.model, relation_limit)

        if model is not None and hasattr(model.objects, method) and callable(getattr(model.objects, method)):
            filters = getattr(model.objects, method)(**kwargs)
            if isinstance(filters, Q):
                self._add_prefix(qset=filters, prefix=relation_limit)
                return filters
        return None

    def _get_alternatives_filter(
        self,
        relations_limit: list[str] | tuple[str, ...],
        method: str,
        **kwargs,
    ) -> Q:
        """
        Row filter of a group of alternative paths: a row is visible when any of the paths leads to a visible row.

        A path without a filter shows every row whatever the other paths say, so the group does not filter.
        When the filters cross a to-many relation the OR of the joins repeats the rows: ``distinct()`` is up
        to the caller, as for any other filter on such a relation.
        """
        qsets = Q()
        for relation_limit in relations_limit:
            filters = self._get_related_filter(relation_limit, method, **kwargs)
            if not filters:
                return Q()
            qsets |= filters
        return qsets
