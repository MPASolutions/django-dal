from django.http import JsonResponse
from django.urls import include, path
from tests.testapp.models import Farm

from django_dal.decorators import basic_login
from django_dal.params import cxpr


def context_view(request):
    """What cxpr holds during the request, and the farms the row filter lets through."""
    return JsonResponse(
        {
            "user": cxpr.user.username if cxpr.user else None,
            "group": cxpr.group.name if cxpr.group else None,
            "anno": cxpr.anno,
            "farms": sorted(Farm.objects.values_list("name", flat=True)),
        }
    )


@basic_login
def protected_view(request):
    """View behind basic_login."""
    return JsonResponse({"user": cxpr.user.username})


urlpatterns = [
    path("context/", context_view),
    path("protected/", protected_view),
    path("dal/", include("django_dal.urls")),
]
