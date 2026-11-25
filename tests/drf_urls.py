"""
DRF views routed for the system checks.

The class querysets are built at import, as in the host projects, so their DAL row
filter is computed without a user in the context.
"""

from django.urls import include, path
from rest_framework import generics, mixins, viewsets
from tests.testapp.models import Farm, Legacy, Node

from django_dal.params import cxpr


class FarmClassQuerysetView(viewsets.GenericViewSet, mixins.ListModelMixin):
    """DAL model with a class queryset: exposes every tenant."""

    queryset = Farm.objects.all()


class NodeClassQuerysetView(generics.ListAPIView):
    """DAL tree model with a class queryset, routed under a nested include."""

    queryset = Node.objects.all()


class FarmNoneQuerysetView(viewsets.GenericViewSet, mixins.ListModelMixin):
    """The correct form: empty class queryset and get_queryset computed at every request."""

    queryset = Farm.objects.none()

    def get_queryset(self):
        """Farms of the tenants of the user in the context."""
        return Farm.objects.filter(tenant__members=cxpr.user)


class FarmEmptyQuerysetView(generics.ListAPIView):
    """Empty class queryset without get_queryset: shows nothing, exposes nothing."""

    queryset = Farm.objects.none()


class FarmGetQuerysetView(generics.ListAPIView):
    """Class queryset kept, but get_queryset rebuilds it at every request."""

    queryset = Farm.objects.all()

    def get_queryset(self):
        """Farms filtered by the DAL for the user of the request."""
        return Farm.objects.all()


class LegacyClassQuerysetView(generics.ListAPIView):
    """Class queryset on a model outside the DAL."""

    queryset = Legacy.objects.all()


class FarmManagerView(generics.ListAPIView):
    """A manager instead of a queryset: DRF calls get_queryset of the manager at every request."""

    queryset = Farm.objects


class FarmUnroutedView(generics.ListAPIView):
    """Same defect as FarmClassQuerysetView, but no url reaches it."""

    queryset = Farm.objects.all()


urlpatterns = [
    path("farms/", FarmClassQuerysetView.as_view({"get": "list"})),
    path("farms-detail/", FarmClassQuerysetView.as_view({"get": "list"})),
    path("nested/", include([path("nodes/", NodeClassQuerysetView.as_view())])),
    path("farms-none/", FarmNoneQuerysetView.as_view({"get": "list"})),
    path("farms-empty/", FarmEmptyQuerysetView.as_view()),
    path("farms-get-queryset/", FarmGetQuerysetView.as_view()),
    path("legacy/", LegacyClassQuerysetView.as_view()),
    path("farms-manager/", FarmManagerView.as_view()),
]
