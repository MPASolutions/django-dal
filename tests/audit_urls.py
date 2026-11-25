"""
Views routed for the anonymous audit command.

Each view stands for a way a project protects a route, or leaves it open, and for what an anonymous
request does with the DAL models once it gets in.
"""

import socket

from django.contrib.admin import AdminSite
from django.contrib.auth.decorators import login_not_required, login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponseForbidden, JsonResponse
from django.urls import path, re_path
from django.utils.decorators import method_decorator
from django.views.generic import DetailView, View
from rest_framework import generics, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from tests.testapp.models import Farm, Tenant

from django_dal.params import cxpr


def farm_names():
    """Names of the farms the row filter lets through."""
    return sorted(Farm.objects.values_list("name", flat=True))


def anonymous_farms(request):
    """Open view that reads a DAL model."""
    return JsonResponse({"farms": farm_names()})


@login_required
def logged_farms(request):
    """Same read behind login_required."""
    return JsonResponse({"farms": farm_names()})


@login_not_required
def public_farms(request):
    """Open on purpose, also under LoginRequiredMiddleware."""
    return JsonResponse({"farms": farm_names()})


def checked_farms(request):
    """Login checked by hand in the body."""
    if not request.user.is_authenticated:
        return HttpResponseForbidden()
    return JsonResponse({"farms": farm_names()})


def run_farms(request):
    """Reads the DAL model inside cxpr.run, as the public maps do."""
    return JsonResponse({"farms": cxpr.run({}, farm_names)})


def writing_view(request):
    """Writes on a GET: the probe must refuse it."""
    Tenant._base_manager.create(name="written-by-a-get")
    return JsonResponse({})


def network_view(request):
    """Calls an outside service: the probe must refuse the connection."""
    socket.create_connection(("192.0.2.1", 80), timeout=1)
    return JsonResponse({})


class FarmDetailView(DetailView):
    """Open detail of a DAL model."""

    model = Farm


class FarmLoginDetailView(LoginRequiredMixin, DetailView):
    """Detail behind the mixin of Django."""

    model = Farm


@method_decorator(login_required, name="dispatch")
class FarmDecoratedView(View):
    """Class with the login decorator on dispatch."""

    def get(self, request):
        """Farms of the user."""
        return JsonResponse({"farms": farm_names()})


class WebixLikeView(View):
    """Stands for a generic view of django_webix, which checks the view permission in dispatch."""

    __module__ = "django_webix.views.generic.base"
    check_permissions = True
    view_permission = None

    def has_view_permission(self, request):
        """The anonymous user has no permission."""
        return request.user.has_perm("testapp.view_farm")

    def dispatch(self, request, *args, **kwargs):
        """Deny before the view runs."""
        if not self.has_view_permission(request=request):
            return HttpResponseForbidden()
        return super().dispatch(request, *args, **kwargs)


class WebixProjectView(WebixLikeView):
    """Project view that extends the dispatch of django_webix."""

    def dispatch(self, request, *args, **kwargs):
        """Calls the dispatch of django_webix."""
        return super().dispatch(request, *args, **kwargs)


class WebixOpenView(WebixLikeView):
    """Project view that turns the permissions off."""

    check_permissions = False


class FarmListAPIView(generics.ListAPIView):
    """DRF view behind IsAuthenticated."""

    permission_classes = [permissions.IsAuthenticated]
    queryset = Farm.objects.none()

    def get_queryset(self):
        """Farms of the user of the request."""
        return Farm.objects.all()

    def list(self, request, *args, **kwargs):
        """Names only, without a serializer."""
        return Response(sorted(self.get_queryset().values_list("name", flat=True)))


class FarmOpenAPIView(APIView):
    """DRF view open to everyone."""

    permission_classes = [permissions.AllowAny]

    def get(self, request):
        """Farms the row filter lets through."""
        return Response(farm_names())


urlpatterns = [
    path("anonymous/", anonymous_farms),
    path("logged/", logged_farms),
    path("public/", public_farms),
    path("checked/", checked_farms),
    path("run/", run_farms),
    path("writing/", writing_view),
    path("network/", network_view),
    path("farms/<int:pk>/", FarmDetailView.as_view()),
    path("farms/<int:pk>/login/", FarmLoginDetailView.as_view()),
    path("decorated/", FarmDecoratedView.as_view()),
    path("webix/", WebixLikeView.as_view()),
    path("webix/project/", WebixProjectView.as_view()),
    path("webix/open/", WebixOpenView.as_view()),
    path("api/farms/", FarmListAPIView.as_view()),
    path("api/open/", FarmOpenAPIView.as_view()),
    re_path(r"^regex/(?P<code>[a-z]+)/$", anonymous_farms),
    path("admin/", AdminSite(name="audit_admin").urls),
]
