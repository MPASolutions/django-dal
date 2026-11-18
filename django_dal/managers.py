from django.db.models.manager import Manager

from django_dal.mixins import DALFilterMixin
from django_dal.mptt_managers import DALTreeManager  # noqa: F401
from django_dal.query import DALQuerySet
from django_dal.utils import check_permission


class DALManager(DALFilterMixin, Manager.from_queryset(DALQuerySet)):
    def get_queryset(self, ignore_filters=False):

        check_permission(self.model, "view")

        queryset = super().get_queryset()
        if ignore_filters is False:
            queryset = queryset.filter(self.get_filter())
        return queryset
