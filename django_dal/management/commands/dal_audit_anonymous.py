import inspect
import json
import re
import socket
import tempfile
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from unittest import mock

from django.conf import settings
from django.contrib.auth.mixins import AccessMixin
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connections, models, transaction
from django.test import Client
from django.test.utils import override_settings
from django.urls import Resolver404, URLPattern, URLResolver, get_resolver, resolve
from django.urls.resolvers import LocalePrefixPattern, RegexPattern, RoutePattern

import django_dal.managers
import django_dal.models
import django_dal.mptt_managers
import django_dal.query
import django_dal.utils
from django_dal.managers import DALManager
from django_dal.mptt_managers import DALTreeManager
from django_dal.params import ContextParams

try:
    from rest_framework import permissions as drf_permissions
    from rest_framework.views import APIView
except ImportError:
    # without rest_framework there are no API views to classify
    drf_permissions = None
    APIView = None

YES = "yes"
NO = "no"
UNKNOWN = "unknown"

ROUTE_PARAMETER = re.compile(r"<(?:(?P<converter>[^>:]+):)?(?P<name>[^>]+)>")
SAMPLE_VALUES = {
    "int": "1",
    "str": "1",
    "slug": "1",
    "path": "1",
    "uuid": "00000000-0000-0000-0000-000000000001",
}

READ_ONLY_VENDORS = ("postgresql", "sqlite")


class NetworkBlocked(Exception):
    """Outbound connection attempted by a view during the probe."""


def refuse_network(*args: object, **kwargs: object) -> None:
    """Stand-in of the socket functions during the probe."""
    raise NetworkBlocked("outbound connection refused by dal_audit_anonymous")


def code_names(func: Callable, depth: int = 0) -> set[str]:
    """
    Qualified names of the code of a view, of the functions it wraps and of the callables its wrappers close over.

    ``functools.wraps`` copies ``__qualname__`` from the view to the wrapper, the qualname of the code is kept.
    """
    names = set()
    seen = 0
    while func is not None and seen < 20:
        seen += 1
        code = getattr(func, "__code__", None)
        if code is not None:
            names.add(code.co_qualname)
        for cell in getattr(func, "__closure__", None) or ():
            try:
                value = cell.cell_contents
            except ValueError:
                # cell not filled yet
                continue
            items = value if isinstance(value, (list, tuple)) else [value]
            for item in items:
                if depth < 3 and callable(item) and hasattr(item, "__code__"):
                    names |= code_names(item, depth + 1)
        func = getattr(func, "__wrapped__", None)
    return names


def get_login_decorator(func: Callable) -> str | None:
    """Name of the first login decorator found on the view, None without one."""
    # code qualnames of the decorators that send the anonymous user to the login or deny him
    decorators = (
        "login_required",
        "permission_required",
        "staff_member_required",
        "user_passes_test",
        "AdminSite.admin_view",
        "basic_login",
        "script_login_required",
        "app_login_required",
    )
    for name in sorted(code_names(func)):
        # the urls of the admin sites call admin_view at every request, from the wrap of get_urls
        if name.endswith(".get_urls.<locals>.wrap.<locals>.wrapper"):
            return "admin_view"
        for decorator in decorators:
            if name == decorator or name.startswith(decorator + "."):
                return decorator
    return None


def get_source(func: Callable) -> str:
    """Source of the function under its decorators, empty when it is not available."""
    while getattr(func, "__wrapped__", None) is not None:
        func = func.__wrapped__
    try:
        return inspect.getsource(func)
    except (OSError, TypeError):
        return ""


def has_body_check(func: Callable) -> bool:
    """True when the source of the function checks the user by hand."""
    return (
        re.search(r"is_authenticated|is_anonymous|has_perm|is_staff|is_superuser|PermissionDenied", get_source(func))
        is not None
    )


def classify_drf(callback: Callable, view_class: type) -> tuple[str, str]:
    """Login of a DRF view from its permission classes: only the classes of DRF are known."""
    if view_class.get_permissions is not APIView.get_permissions:
        return UNKNOWN, "DRF get_permissions overridden"
    permission_classes = list(callback.initkwargs.get("permission_classes", view_class.permission_classes))
    names = [
        getattr(permission_class, "__name__", type(permission_class).__name__)
        for permission_class in permission_classes
    ]
    for permission_class in permission_classes:
        if permission_class in (
            drf_permissions.IsAuthenticated,
            drf_permissions.IsAdminUser,
            drf_permissions.DjangoModelPermissions,
            drf_permissions.DjangoObjectPermissions,
        ):
            return YES, f"DRF {permission_class.__name__}"
    if not permission_classes:
        return NO, "DRF without permission_classes"
    if all(
        permission_class
        in (
            drf_permissions.AllowAny,
            drf_permissions.IsAuthenticatedOrReadOnly,
            drf_permissions.DjangoModelPermissionsOrAnonReadOnly,
        )
        for permission_class in permission_classes
    ):
        return NO, f"DRF {', '.join(names)}"
    return UNKNOWN, f"DRF {', '.join(names)}"


def classify_class(view_class: type) -> tuple[str, str]:
    """Login of a class based view from its mixins and its dispatch."""
    if issubclass(view_class, AccessMixin):
        for klass in view_class.__mro__:
            if klass.__module__ == "django.contrib.auth.mixins" and klass is not AccessMixin:
                return YES, klass.__name__
        return UNKNOWN, "AccessMixin subclass"

    decorator = get_login_decorator(view_class.dispatch)
    if decorator is not None:
        return YES, f"{decorator} on dispatch"

    # the generic views of django_webix deny in dispatch the users without the view permission of the model
    webix_dispatch = next(
        (
            klass.__dict__["dispatch"]
            for klass in view_class.__mro__
            if "dispatch" in klass.__dict__ and klass.__module__.startswith("django_webix.")
        ),
        None,
    )
    if webix_dispatch is not None and "has_view_permission" in get_source(webix_dispatch):
        if getattr(view_class, "check_permissions", True) is False:
            return NO, "django_webix check_permissions = False"
        if getattr(view_class, "view_permission", None) is True:
            return NO, "django_webix view_permission = True"
        if view_class.dispatch is webix_dispatch or "super(" in get_source(view_class.dispatch):
            return YES, "django_webix has_view_permission"

    for method_name in ("dispatch", "get"):
        method = getattr(view_class, method_name, None)
        if method is None or (getattr(method, "__module__", "") or "").startswith("django."):
            continue
        if has_body_check(method):
            return UNKNOWN, f"check in {method_name}"
    return NO, "no login check found"


def classify(callback: Callable) -> tuple[str, str]:
    """
    Whether the view of a route requires the login, and the reason.

    It recognizes LoginRequiredMiddleware, the login decorators on the view or on its dispatch, the auth mixins of
    Django, the permission classes of DRF and the permission check in the dispatch of django_webix. A check written
    by hand in the view or in its dispatch is ``unknown``.
    """
    has_login_middleware = "django.contrib.auth.middleware.LoginRequiredMiddleware" in settings.MIDDLEWARE
    if has_login_middleware and getattr(callback, "login_required", True):
        return YES, "LoginRequiredMiddleware"
    decorator = get_login_decorator(callback)
    if decorator is not None:
        return YES, decorator

    view_class = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
    if APIView is not None and isinstance(view_class, type) and issubclass(view_class, APIView):
        return classify_drf(callback, view_class)
    if isinstance(view_class, type):
        return classify_class(view_class)
    if has_body_check(callback):
        return UNKNOWN, "check in the view"
    return NO, "no login check found"


def get_declared_models(callback: Callable) -> list[str]:
    """DAL models declared by the view class through model, queryset or the model of the form class."""
    view_class = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
    if not isinstance(view_class, type):
        return []
    found = []
    model = getattr(view_class, "model", None)
    if isinstance(model, type) and issubclass(model, models.Model):
        found.append(model)
    queryset = getattr(view_class, "queryset", None)
    if isinstance(queryset, (models.QuerySet, models.Manager)):
        found.append(queryset.model)
    form_class = getattr(view_class, "form_class", None)
    form_model = getattr(getattr(form_class, "_meta", None), "model", None)
    if isinstance(form_model, type) and issubclass(form_model, models.Model):
        found.append(form_model)
    return sorted(
        {
            model._meta.label
            for model in found
            if isinstance(getattr(model, "objects", None), (DALManager, DALTreeManager))
        }
    )


def get_view_name(callback: Callable) -> str:
    """Dotted name of the view class, or of the function under its decorators."""
    target = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
    if not isinstance(target, type):
        target = callback
        while getattr(target, "__wrapped__", None) is not None:
            target = target.__wrapped__
    return f"{getattr(target, '__module__', '?')}.{getattr(target, '__qualname__', repr(target))}"


def sample_piece(pattern: RoutePattern | RegexPattern | LocalePrefixPattern) -> str | None:
    """Piece of a path that the pattern matches, with a sample value for each parameter; None if not built."""
    route = str(pattern)
    if isinstance(pattern, RegexPattern):
        route = route.removeprefix("^").removesuffix("$").removesuffix("\\Z")
        return route if re.fullmatch(r"[\w/.\-~]*", route) else None
    values = []
    for match in ROUTE_PARAMETER.finditer(route):
        values.append(SAMPLE_VALUES.get(match["converter"] or "str"))
    if None in values:
        return None
    return ROUTE_PARAMETER.sub(lambda match: SAMPLE_VALUES[match["converter"] or "str"], route)


def execute_sql(alias: str, sql: str) -> None:
    """Run a statement without parameters on the alias."""
    with connections[alias].cursor() as cursor:
        cursor.execute(sql)


def walk(url_patterns: list, pieces: tuple = ()) -> Iterator[tuple[tuple, Callable]]:
    """Every routed pattern, with the patterns of the resolvers that include it."""
    for url_pattern in url_patterns:
        if isinstance(url_pattern, URLResolver):
            yield from walk(url_pattern.url_patterns, pieces + (url_pattern.pattern,))
        elif isinstance(url_pattern, URLPattern):
            yield pieces + (url_pattern.pattern,), url_pattern.callback


def get_sample_path(pieces: tuple, callback: Callable) -> str | None:
    """Path of the route that resolves to its own view, None when it cannot be built."""
    samples = [sample_piece(piece) for piece in pieces]
    if None in samples:
        return None
    path = "/" + "".join(samples)
    try:
        match = resolve(path)
    except Resolver404:
        return None
    if match.func is not callback:
        return None
    return path


class Command(BaseCommand):
    """
    python manage.py dal_audit_anonymous --static|--probe [--format table|json] [--all] [--prefix /x/]
    """

    help = (
        "Read only audit of the routes an anonymous user reaches: login required by the view and DAL models touched. "
        "--static reads the views, --probe also sends an anonymous GET to every route, inside read only transactions "
        "rolled back, with the outbound connections refused."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        """Mode, format and filters of the output."""
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--static", action="store_true", help="Read the views only, send no request.")
        mode.add_argument("--probe", action="store_true", help="Send an anonymous GET to every route.")
        parser.add_argument("--format", choices=["table", "json"], default="table")
        parser.add_argument("--all", action="store_true", help="List also the routes that require the login.")
        parser.add_argument(
            "--prefix", action="append", default=[], help="Only the routes that start with this path (repeatable)."
        )

    def handle(self, *args: str, **options: object) -> None:
        """Classify every route, probe them if asked, print the rows and the summary."""
        if options["probe"]:
            vendors = {alias: connections[alias].vendor for alias in connections}
            unsupported = {alias: vendor for alias, vendor in vendors.items() if vendor not in READ_ONLY_VENDORS}
            if unsupported:
                raise CommandError(f"--probe needs a read only transaction, not available on {unsupported}.")

        # the urlconf is imported here, before the probe records anything
        rows = []
        for pieces, callback in walk(get_resolver().url_patterns):
            route = "/" + "".join(str(piece) for piece in pieces)
            if options["prefix"] and not route.startswith(tuple(options["prefix"])):
                continue
            login, reason = classify(callback)
            rows.append(
                {
                    "route": route,
                    "view": get_view_name(callback),
                    "login": login,
                    "reason": reason,
                    "models": get_declared_models(callback),
                    "pieces": pieces,
                    "callback": callback,
                }
            )

        if options["probe"]:
            self.probe(rows)

        for row in rows:
            row.pop("pieces")
            row.pop("callback")
        summary = {
            "mode": "probe" if options["probe"] else "static",
            "routes": len(rows),
            "login_no": sum(row["login"] == NO for row in rows),
            "login_unknown": sum(row["login"] == UNKNOWN for row in rows),
            "with_dal_models": sum(bool(row["models"]) for row in rows),
        }
        if options["probe"]:
            summary["probed"] = sum(row["path"] is not None for row in rows)
            # the routes not probed keep the declared models, the summary counts what the requests touched
            summary["with_dal_models"] = sum(bool(row["calls"]) for row in rows)
        if not options["all"]:
            rows = [row for row in rows if row["login"] != YES or (options["probe"] and row["models"])]

        if options["format"] == "json":
            self.stdout.write(json.dumps({"summary": summary, "routes": rows}, indent=2))
            return
        self.write_table(rows, summary, options["probe"])

    def probe(self, rows: list[dict]) -> None:
        """Anonymous GET of every route with a path: records the DAL permissions checked during the request."""
        recorder = {"active": False, "run_depth": 0, "calls": set()}
        original_check_permission = django_dal.utils.check_permission
        original_run = ContextParams.run

        def recording_check_permission(model: type[models.Model] | models.Model | None, perm_name: str) -> None:
            """check_permission of the package, recording the calls of the anonymous request."""
            if recorder["active"] and model is not None:
                recorder["calls"].add((model._meta.label, perm_name, recorder["run_depth"] > 0))
            return original_check_permission(model, perm_name)

        def tracking_run(context_params: ContextParams, *args: object, **kwargs: object) -> object:
            """cxpr.run of the package, counting the nesting."""
            recorder["run_depth"] += 1
            try:
                return original_run(context_params, *args, **kwargs)
            finally:
                recorder["run_depth"] -= 1

        try:
            import sentry_sdk
        except ImportError:
            sentry_sdk = None
        if sentry_sdk is not None:
            # no event of the probe reaches Sentry
            sentry_sdk.init(dsn=None)

        # the test client sets SERVER_NAME only, views that read the Host header need it
        client = Client(raise_request_exception=True, HTTP_HOST="testserver")
        with ExitStack() as patches:
            for module in (
                django_dal.utils,
                django_dal.managers,
                django_dal.models,
                django_dal.mptt_managers,
                django_dal.query,
            ):
                if hasattr(module, "check_permission"):
                    patches.enter_context(mock.patch.object(module, "check_permission", recording_check_permission))
            patches.enter_context(mock.patch.object(ContextParams, "run", tracking_run))
            for name in ("connect", "connect_ex", "sendto"):
                patches.enter_context(mock.patch.object(socket.socket, name, refuse_network))
            patches.enter_context(mock.patch.object(socket, "create_connection", refuse_network))
            patches.enter_context(mock.patch.object(tempfile, "NamedTemporaryFile", refuse_network))
            patches.enter_context(mock.patch.object(tempfile, "mkstemp", refuse_network))
            patches.enter_context(
                override_settings(
                    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                    CACHES={
                        alias: {
                            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                            "LOCATION": f"dal-audit-{alias}",
                        }
                        for alias in settings.CACHES
                    },
                    STORAGES={
                        **settings.STORAGES,
                        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
                    },
                    SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
                    ALLOWED_HOSTS=[*settings.ALLOWED_HOSTS, "testserver"],
                    SECURE_SSL_REDIRECT=False,
                )
            )

            for row in rows:
                row["path"] = get_sample_path(row["pieces"], row["callback"])
                row["status"] = None
                row["error"] = None
                row["calls"] = []
                if row["path"] is None:
                    row["error"] = "not probed: no sample path"
                    continue
                recorder["calls"] = set()
                with ExitStack() as transactions:
                    for alias in connections:
                        self.enter_read_only(transactions, alias)
                    recorder["active"] = True
                    try:
                        row["status"] = client.get(row["path"], follow=False).status_code
                    except Exception as e:  # any failure of the view is a result of the probe
                        row["status"] = 500
                        row["error"] = f"{type(e).__name__}: {str(e)[:200]}"
                    finally:
                        recorder["active"] = False
                row["calls"] = [
                    {"model": model, "perm": perm_name, "in_run": in_run}
                    for model, perm_name, in_run in sorted(recorder["calls"])
                ]
                row["models"] = sorted({model for model, perm_name, in_run in recorder["calls"]})

    @staticmethod
    def enter_read_only(stack: ExitStack, alias: str) -> None:
        """Atomic block on the alias, read only and rolled back on exit."""
        connection = connections[alias]
        if connection.vendor == "sqlite":
            # query_only belongs to the connection: it is turned off after the rollback
            stack.callback(execute_sql, alias, "PRAGMA query_only = OFF")
        stack.enter_context(transaction.atomic(using=alias))
        stack.callback(transaction.set_rollback, True, using=alias)
        if connection.vendor == "postgresql":
            execute_sql(alias, "SET TRANSACTION READ ONLY")
        else:
            execute_sql(alias, "PRAGMA query_only = ON")

    def write_table(self, rows: list[dict], summary: dict, probe: bool) -> None:
        """Rows aligned in columns, then the summary."""
        headers = ["ROUTE", "VIEW", "LOGIN", "REASON", "DAL MODELS"]
        if probe:
            headers.extend(["STATUS", "ERROR"])
        lines = []
        for row in rows:
            if probe:
                dal_models = ", ".join(
                    f"{call['model']}:{call['perm']}{' (run)' if call['in_run'] else ''}" for call in row["calls"]
                )
            else:
                dal_models = ", ".join(row["models"])
            line = [row["route"], row["view"], row["login"], row["reason"], dal_models or "-"]
            if probe:
                line.extend([str(row["status"]) if row["status"] is not None else "-", row["error"] or "-"])
            lines.append(line)
        widths = [max(len(line[index]) for line in [headers] + lines) for index in range(len(headers))]
        for line in [headers] + lines:
            self.stdout.write("  ".join(value.ljust(width) for value, width in zip(line, widths)).rstrip())
        self.stdout.write("")
        self.stdout.write(", ".join(f"{key}: {value}" for key, value in summary.items()))
