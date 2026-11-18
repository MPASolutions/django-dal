from inspect import signature

from django.db import models
from django.db.models import Q
from django.db.models.fields.related import ForeignObjectRel


class DALFilterMixin:
    """Row filter built along ``Meta.relations_limit``, shared by DALManager and DALTreeManager."""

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

    def get_filter(self, relations_limit=None):
        qsets = Q()

        if (self.model is not None) and (
            (
                (hasattr(self.model._meta, "relations_limit") is True)
                and (isinstance(self.model._meta.relations_limit, list) is True)
            )
            or (relations_limit is not None)
        ):
            if relations_limit is None:
                relations_limit = self.model._meta.relations_limit
            for relation_limit in relations_limit:
                model = self._get_model(self.model, relation_limit)

                if model is not None and hasattr(model.objects, "get_filter") and callable(model.objects.get_filter):
                    filters = model.objects.get_filter()
                    if isinstance(filters, Q):
                        self._add_prefix(qset=filters, prefix=relation_limit)
                        qsets &= filters

        return qsets
