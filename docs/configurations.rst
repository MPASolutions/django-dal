Configurations
==============

Install
-------

``django-dal`` is available on :samp:`https://pypi.python.org/pypi/django-dal/` install it simply with:

.. code-block:: bash

    $ pip install django-dal

Configure
---------

Settings
~~~~~~~~

Add ``django_dal`` to your ``INSTALLED_APPS``

.. code-block:: python

    INSTALLED_APPS = [
        # ...
        'django_dal',
        # ...
    ]

Row filter
----------

``Meta.relations_limit`` lists the paths from a model to the models that own a row filter. The filters of
the paths are joined with AND; a list or a tuple inside the list is a group of alternative paths, joined
with OR:

.. code-block:: python

    class Job(DALModel):
        tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
        executor = models.ForeignKey(Tenant, null=True, on_delete=models.SET_NULL, related_name="executed")

        class Meta:
            # visible to the tenant that owns the job and to the one that does it
            relations_limit = [("tenant", "executor")]

A path of a group that reaches no row filter leaves the whole group without filter. When the filters cross a
to-many relation the OR repeats the rows: add ``distinct()``.

Filter for a given user
~~~~~~~~~~~~~~~~~~~~~~~

``get_filter()`` reads the user of the context. ``get_user_filter(user, scope=None)`` builds the filter for a
user given by the caller, along the same paths: the model that owns the filter states its rows in
``get_own_filter(user, scope=None)`` of its ``objects`` manager, and the other models reach it through
``relations_limit``. A manager that only overrides ``get_filter()`` is refused with ``ImproperlyConfigured``,
since it would filter by the user of the context.

A scope is a named set of paths. ``Meta.relations_limit_scopes`` maps the scope to the paths that replace
``relations_limit``; a model that does not name the scope keeps ``relations_limit``, so the scope is declared
only where the paths differ, and it is passed on along the chain. A manager can override
``get_relations_limit(scope=None)`` to read the paths from elsewhere.

``DALUserManager`` applies no row filter and checks no permission by itself: commands, signals and tests
read every row, and the views ask for the rows of a user.

.. code-block:: python

    class TenantManager(DALUserManager):
        def get_own_filter(self, user, scope=None):
            return Q(members=user)


    class Order(models.Model):
        tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
        executor = models.ForeignKey(Tenant, null=True, on_delete=models.SET_NULL, related_name="carried_out")

        objects = DALUserManager()

        class Meta:
            relations_limit = [("tenant", "executor")]
            relations_limit_scopes = {"accounts": ["tenant"]}


    Order.objects.all()                                # every row
    Order.objects.for_user(request.user)               # orders of his tenants, cashed or carried out
    Order.objects.for_user(request.user, "accounts")   # orders cashed by his tenants

The Meta options are registered by ``django_dal.mixins``, which the managers import: they are available to
the models that do not inherit ``DALModel`` too.

``DJANGO_DAL_USER_FILTER_CLOSED = True`` closes the filter for a given user: the users without access see
no row. ``has_user_access(user)`` of the manager refuses the missing and the anonymous users; override it to
refuse others. The setting is off by default and does not touch ``get_filter()``, which stays open without a
user in the context, as commands, tasks and migrations need.

System checks
-------------

``manage.py check`` (and ``runserver``, ``migrate``) runs the checks of the package, tagged ``security``.

``django_dal.W001``
    A routed Django REST framework view (``GenericAPIView`` or ``ViewSet``) sets a ``queryset`` on the
    class from a model whose default manager is ``DALManager`` or ``DALTreeManager``, and does not override
    ``get_queryset()``. The DAL row filter is applied when the queryset is built, that is at import and
    without a user in the context, so it is empty; ``GenericAPIView.get_queryset()`` only clones that
    queryset at every request and the view exposes the rows of every tenant. Set an empty class queryset
    and build the filtered one at every request:

    .. code-block:: python

        class FarmView(viewsets.ReadOnlyModelViewSet):
            queryset = Farm.objects.none()

            def get_queryset(self):
                return Farm.objects.all()

    Empty querysets (``.none()``) and managers assigned without ``.all()`` are not reported. The check
    does nothing when ``rest_framework`` is not installed, and it is turned off with
    ``SILENCED_SYSTEM_CHECKS = ["django_dal.W001"]``.

``django_dal.W002``
    A model has a foreign key (or a one to one) to one of the tenant models of ``DJANGO_DAL_TENANT_MODELS``
    and its row filter is structurally empty, so every user sees the rows of every tenant. The check is off
    until the setting is defined; ``DJANGO_DAL_UNFILTERED_MODELS`` lists the models approved without a
    filter:

    .. code-block:: python

        DJANGO_DAL_TENANT_MODELS = ["anagrafica.Cantina", "anagrafica.Conferente"]
        DJANGO_DAL_UNFILTERED_MODELS = ["account.UserCantina"]

    The row filter is empty when the default manager is not a DAL manager, or when its ``get_filter()`` is
    the one of the package and ``Meta.relations_limit`` (a list, as the manager reads it) reaches no model
    whose ``objects`` manager overrides ``get_filter()``. The check reads the ``_meta`` of the models and runs
    no query: an overridden ``get_filter()`` counts as a filter whatever it returns, and a manager that
    filters in ``get_queryset()`` only is reported. Many to many fields are not followed, and the auto
    created tables of the many to many are not checked. A foreign key that can be null needs a
    ``get_filter()`` of its own to keep the rows without a tenant: through ``relations_limit`` they are
    excluded.

    The default manager is the first one of the model, not always ``objects``. A ``DALMPTTModel`` that
    inherits ``objects`` (or a child or a proxy of a tree) gets the ``TreeManager`` that mptt adds as
    default manager, which has no row filter and is the one the admin, the model forms and the generic
    views use; set ``default_manager_name = "objects"`` in its ``Meta``.

    A model whose default manager is a ``DALUserManager`` is filtered on request, so the check reads the
    filter for a given user instead: the model is reported when ``get_relations_limit()``, for the default
    paths or for one of the scopes of ``Meta.relations_limit_scopes``, reaches no model whose ``objects``
    manager overrides ``get_own_filter()`` or ``get_user_filter()``. In a group of alternative paths every
    path must reach one.

    An unknown label of ``DJANGO_DAL_TENANT_MODELS`` is reported with the same id. ``manage.py check
    --tag security --fail-level WARNING`` exits with an error code when there are warnings, to stop a CI
    pipeline.

Tests
-----

``ContextParamsMiddleware`` clears the context on the way in only: after a test the user of its last request
is still in the context and filters the queries of the next test. ``django_dal.pytest_plugin`` has the
autouse fixture ``clean_context``, which resets the context params before and after every test. It is not
loaded by default; name it in the root ``conftest.py`` of the project:

.. code-block:: python

    pytest_plugins = ["django_dal.pytest_plugin"]

Management commands
-------------------

``dal_audit_anonymous``
    Read only audit of the routes an anonymous user reaches. For every route of the url resolver it prints
    the view, whether the view requires the login (``yes``, ``no`` or ``unknown``) with the reason, and the
    DAL models the route touches. A view can require the login while it reads a DAL model before checking
    the permission: the probe lists those routes too.

    .. code-block:: shell

        python manage.py dal_audit_anonymous --static
        python manage.py dal_audit_anonymous --probe --format json --prefix /zone/

    ``--static`` reads the views and sends no request: the models are the DAL models declared by the view
    class (``model``, ``queryset``, the model of ``form_class``). ``--probe`` also sends an anonymous GET
    (never a POST) to every route with the test client and records the DAL permissions checked during the
    request (model, permission and whether the call ran inside ``cxpr.run``). Every request runs inside an
    atomic block on each database alias, made read only (``SET TRANSACTION READ ONLY`` on PostgreSQL,
    ``PRAGMA query_only`` on SQLite) and rolled back; the command refuses the probe on other databases.
    During the probe the outbound sockets and ``tempfile.NamedTemporaryFile``/``mkstemp`` are refused,
    Sentry is turned off, email goes to the locmem backend, the caches are locmem, the default storage is
    in memory and the sessions are signed cookies, so no row, session, mail or file is left. The sample path
    of a route puts ``1`` in the ``int``, ``str``, ``slug`` and ``path`` parameters and a fixed uuid in the
    ``uuid`` ones; routes with a regex or a custom converter are not probed.

    The login is ``yes`` for ``LoginRequiredMiddleware`` (without ``login_not_required``), for the
    decorators ``login_required``, ``permission_required``, ``user_passes_test``, ``staff_member_required``,
    ``AdminSite.admin_view``, ``basic_login``, ``script_login_required`` and ``app_login_required`` on the
    view or on its ``dispatch``, for the urls of an admin site built by the ``wrap`` of ``get_urls`` (they
    call ``admin_view`` at every request), for the auth mixins of Django, for the DRF classes ``IsAuthenticated``, ``IsAdminUser``,
    ``DjangoModelPermissions`` and ``DjangoObjectPermissions``, and for a ``dispatch`` of ``django_webix``
    that checks ``has_view_permission``. It is ``no`` for ``AllowAny``, ``IsAuthenticatedOrReadOnly``,
    ``DjangoModelPermissionsOrAnonReadOnly`` or no permission class, and for views without any of the
    above. It is ``unknown`` for other DRF permission classes (subclasses and composed permissions
    included), for an overridden ``get_permissions``, and for views whose body, ``get`` or ``dispatch``
    checks the user by hand (``is_authenticated``, ``has_perm``, ``PermissionDenied`` and similar). Queries
    through ``_base_manager`` and writes outside the database are not seen.

    Without ``--all`` the output leaves out the routes that require the login and touch no DAL model.
