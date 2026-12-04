from typing import TYPE_CHECKING, Self

from django.db.models.query import QuerySet
from django.db.models.utils import resolve_callables
from mptt.querysets import TreeQuerySet

from django_dal.utils import check_permission

if TYPE_CHECKING:
    # the querysets are imported while the models load: the user classes are needed by the type hints only
    from django.contrib.auth.models import AbstractBaseUser, AnonymousUser


class DALQuerySet(QuerySet):

    def update(self, **kwargs):
        # raise exception if no permission
        check_permission(self.model, "change")
        return super().update(**kwargs)

    def delete(self):
        # raise exception if no permission
        check_permission(self.model, "delete")
        return super().delete()

    def bulk_create(self, objs, *args, **kwargs):
        # raise exception if no permission
        check_permission(self.model, "add")
        return super().bulk_create(objs, *args, **kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        # raise exception if no permission
        check_permission(self.model, "change")
        return super().bulk_update(objs, fields, batch_size=batch_size)

    def update_or_create(self, defaults=None, create_defaults=None, **kwargs):
        defaults = defaults or {}
        # as in Django: create_defaults are used when the row is created, defaults when it is updated
        if create_defaults is None:
            create_defaults = defaults
        self._for_write = True
        obj, created = self.get_or_create(create_defaults, **kwargs)
        if created:
            return obj, created
        for k, v in resolve_callables(defaults):
            setattr(obj, k, v)
        obj.save(using=self.db)
        return obj, False


class DALUserQuerySet(QuerySet):
    """Queryset of DALUserManager: it checks no permission and is filtered on request, for a given user."""

    def for_user(
        self,
        user: "AbstractBaseUser | AnonymousUser | None",
        scope: str | None = None,
    ) -> Self:
        """Rows the user sees along the paths of the scope, by the ``get_user_filter`` of the default manager."""
        return self.filter(self.model._default_manager.get_user_filter(user, scope=scope))


class DALTreeQuerySet(TreeQuerySet, DALQuerySet):
    def get_descendants(self, *args, **kwargs):
        """
        Alias to `DALTreeManager.get_queryset_descendants`, which keeps the DAL row filter.
        """
        return self.model._default_manager.get_queryset_descendants(self, *args, **kwargs)

    get_descendants.queryset_only = True

    def get_ancestors(self, *args, **kwargs):
        """
        Alias to `DALTreeManager.get_queryset_ancestors`, which keeps the DAL row filter.
        """
        return self.model._default_manager.get_queryset_ancestors(self, *args, **kwargs)

    get_ancestors.queryset_only = True
