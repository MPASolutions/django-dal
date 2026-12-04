from django.db.models.manager import Manager

from django_dal.mixins import DALFilterMixin
from django_dal.mptt_managers import DALTreeManager  # noqa: F401
from django_dal.query import DALQuerySet, DALUserQuerySet
from django_dal.utils import check_permission


class DALManager(DALFilterMixin, Manager.from_queryset(DALQuerySet)):
    def get_queryset(self, ignore_filters=False):

        check_permission(self.model, "view")

        queryset = super().get_queryset()
        if ignore_filters is False:
            queryset = queryset.filter(self.get_filter())
        return queryset


class DALUserManager(DALFilterMixin, Manager.from_queryset(DALUserQuerySet)):
    """
    Manager that applies no row filter and checks no permission by itself.

    Commands, signals and tests read every row; the views ask for the rows of a user with
    ``for_user(user, scope=None)``, built by ``get_user_filter`` along ``Meta.relations_limit`` or the
    paths of the scope.
    """
