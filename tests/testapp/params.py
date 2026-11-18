"""Context params of the test project, read from the request as a host project would."""

from django.contrib.auth.models import Group, User
from tests.testapp.models import Tenant

from django_dal.params import ContextParam, ContextParams


class ProjectContextParams(ContextParams):
    """Context params of the test project: user, group, tenant and year."""

    params = [
        ContextParam("user", User, "Current user"),
        ContextParam("group", Group, "Current group"),
        ContextParam("tenant", Tenant, "Active tenant", keep_on_switch=True),
        ContextParam("anno", int, "Working year", default=2026),
    ]

    def get_from_request(self, request):
        if not request.user.is_authenticated:
            return {}
        return {"user": request.user, "group": request.user.groups.first()}

    def get_from_request_post(self, request):
        if "anno" not in request.POST:
            return {}
        return {"anno": int(request.POST["anno"])}
