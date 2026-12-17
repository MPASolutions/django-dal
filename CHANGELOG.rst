.. :changelog:

.. _KeepAChangelog: http://keepachangelog.com/

Change Log
----------

All notable changes to this project will be documented in this file.

The format is based on KeepAChangelog_.
This project uses calendar versioning (YY.M.PATCH).

[Unreleased]
++++++++++++

Changed
~~~~~~~
* The documentation is published on Read the Docs at https://django-dal.readthedocs.io,
  built from ``.readthedocs.yaml`` and ``docs/requirements.txt``. The project URLs and the README link to it.
* The Sphinx configuration no longer calls the deprecated ``sphinx_rtd_theme.get_html_theme_path()``.

[26.12.1] 2026-12-17
++++++++++++++++++++

Added
~~~~~
* PyPI metadata: a project description, the maintainers, the changelog URL and ``readme`` content type
  ``text/x-rst``.

Changed
~~~~~~~
* License declared as the SPDX expression ``GPL-3.0-only`` with ``license-files``; the deprecated license table and
  license classifier are gone. The build requires ``setuptools>=77``.
* ``django-mptt`` is limited to ``>=0.17,<0.22``: django-mptt 0.22 makes 9 ``DALTreeManager`` tests fail (wrong
  tree node positions after inserts), while 0.17 to 0.21 pass the whole suite.
* ``Django`` is limited to ``>=6.0,<6.1``, the series the package is tested on.
* The README license badge now says GPLv3, as the ``LICENSE`` file.
* Enogis srl and Arwa are added to the authors; the credits also list the contributors
  found in the history.


[26.12.0] 2026-12-17
++++++++++++++++++++

Added
~~~~~
* ``DALUserManager`` and ``DALUserQuerySet``: a manager that applies no row filter and checks no permission by itself,
  meant for commands, signals and tests. Views ask for the rows of a given user with ``for_user(user, scope=None)``.
* ``get_user_filter(user, scope=None)`` on the managers: the row filter for a user given by the caller, instead of the
  user of the context. Models can override ``get_own_filter()`` and ``has_user_access()`` to customize it.
* ``Meta.relations_limit_scopes``: maps a scope name to the paths followed instead of ``Meta.relations_limit``.
* ``Meta.relations_limit`` accepts a list or tuple of alternative paths, joined with OR (for example
  ``["farm", ("tenant", "executor")]``). The other paths are still joined with AND.
* Setting ``DJANGO_DAL_USER_FILTER_CLOSED``: with it on, users without access (missing or anonymous) get no rows from
  ``get_user_filter``.
* System check ``django_dal.W001``: warns on DRF views that set a class ``queryset`` on a DAL model, because the row
  filter is applied at import time without a user and the view would expose the rows of every tenant.
* System check ``django_dal.W002`` and settings ``DJANGO_DAL_TENANT_MODELS`` and ``DJANGO_DAL_UNFILTERED_MODELS``:
  warns on models with a foreign key to a tenant model whose row filter is structurally empty.
* Management command ``dal_audit_anonymous`` (``--static`` or ``--probe``): read only audit of the routes an anonymous
  user reaches and of the DAL models they touch.
* Pytest plugin ``django_dal.pytest_plugin``: an autouse fixture that resets the context params around every test.
  Enable it with ``pytest_plugins = ["django_dal.pytest_plugin"]`` in the project ``conftest.py``.
* Test suite based on pytest, with the ``dev`` extra (``pytest``, ``pytest-django``, ``coverage``).

Changed
~~~~~~~
* Breaking: the package now requires ``Django>=6.0`` and declares ``cryptography``, ``djangorestframework`` and
  ``pyjwt`` as dependencies (they were imported but not declared). Python 3.12 or newer is still required.
  Projects on Django 5.x must stay on 26.10.0.
* ``ContextParam.type`` can be a class, a list or a tuple of classes in every code path (``set()``, ``get_user()`` and
  ``set_values_json_str()`` handled only a single class before).
* ``cxpr.user = value`` now sets the context variable instead of replacing the attribute on the proxy.
* ``DALQuerySet.update_or_create`` supports ``create_defaults`` as in Django, and ``bulk_create`` forwards every
  argument to Django.
* ``DALModel.delete()`` and ``DALMPTTModel.delete()`` now return the value of ``delete()`` as Django does.
* The row filter code moved to a shared ``DALFilterMixin``: ``DALManager`` and ``DALTreeManager`` behave as before.
* Removed ``default_app_config`` (not needed since Django 3.2). The app now registers its system checks in ``ready()``.
* The sdist and wheel are built from ``pyproject.toml`` only (``setup.py``, ``tox.ini`` and ``runtests.py`` are gone).

Fixed
~~~~~
* ``BaseSendFileView`` matches the ``DJANGO_DAL_RULES`` regexes on the normalized path: ``public/../docs/x`` is
  treated as ``docs/x`` and no longer passes as public. A path changed by normalization gets no rule and goes through
  the login and permission checks. The served file must also stay below ``MEDIA_ROOT``.
* ``BaseSendFileView`` raises ``Http404`` for an empty path (it used to return the exception object).
* Tree operations of ``DALTreeManager`` (insert, move, rebuild, new tree id) now see every row, also those outside the
  DAL filter. Before, these operations were restricted by the filter of the user in context.
* ``DALTreeManager.move_node()`` refreshes the tree fields of the nodes first, and a move inside ``delay_mptt_updates``
  also marks the tree the node leaves for rebuild. This avoids corrupted ``lft``/``rght`` values.
* ``DALTreeQuerySet.get_descendants()`` and ``get_ancestors()`` keep the DAL row filter.
* Basic authentication: the first error found in the ``Authorization`` header is returned (a later check could
  overwrite it) and base64 with characters outside the alphabet is rejected.
* ``LazyObject`` values (for example ``request.user``) that were not evaluated yet are evaluated before the type check
  in ``ContextParams.set()``.

Security
~~~~~~~~
* Path traversal and rule bypass in ``BaseSendFileView``: see the two entries in Fixed above.


[26.10.0] 2026-10-15
++++++++++++++++++++

Added
~~~~~
* ``ContextParam(..., keep_on_switch=True)``: the param survives ``ContextParams.run()`` instead of being reset to
  ``None`` in the copied context. Use it for params that say where the process is working (for example the active
  tenant) and not who is asking. Off by default, and values passed to ``run()`` always win.

Changed
~~~~~~~
* ``encode_jwt`` loads the RSA private key once per process (cached by key and passphrase) instead of at every call.
  On a 4096-bit key each load took about 0.5 seconds. A rotated key is a new cache entry.


[26.8.1] 2026-08-19
+++++++++++++++++++

Changed
~~~~~~~
* Internal changes only (GitLab issue templates for sysadmin requests).


[26.8.0] 2026-08-06
+++++++++++++++++++

Fixed
~~~~~
* ``BaseSendFileView`` answers 404 when ``MEDIA_ROOT`` is not set, for example with a remote storage backend. It used
  to fail with a ``TypeError`` and answer 500.


[26.7.0] 2026-07-29
+++++++++++++++++++

Removed
~~~~~~~
* ``django_dal.utils.HttpResponseForbiddenInfo`` is removed. Code that imported it must catch ``PermissionDenied``.

Fixed
~~~~~
* ``check_permission`` raises ``PermissionDenied`` when the user in context lacks the model permission. Django answers
  403 and callers can catch the exception. Since 24.8.0 the function only returned a response object that every
  caller ignored, so the model permission checks of ``DALQuerySet`` and ``DALModel`` were not enforced.

Security
~~~~~~~~
* Model permission checks (``add``, ``change``, ``delete``, ``view``) are enforced again: see Fixed above. Projects
  that relied on them being silent may now see 403 where an action was previously allowed.


[26.6.0] 2026-06-10
+++++++++++++++++++

Fixed
~~~~~
* ``encode_jwt`` no longer crashes on session values that JSON cannot encode (for example ``datetime.date`` kept by
  cache or pickle based sessions). Such values are converted to strings.


[26.1.0] 2026-02-02
+++++++++++++++++++

Changed
~~~~~~~
* The ``docs`` package is excluded from the built distribution, with ``tests``.


[25.12.0] 2025-12-17
++++++++++++++++++++

Added
~~~~~
* ``django_dal.authentication.DALBasicAuthentication``: a DRF ``BasicAuthentication`` that sets ``cxpr.user`` for
  requests authenticated by Django REST framework. It requires ``djangorestframework`` to be installed.

Changed
~~~~~~~
* Breaking: packaging moved to ``pyproject.toml`` (``setup.py``, ``setup.cfg`` and the requirements files are gone).
  The package now requires Python 3.12 or newer and declares Django 5.2 support. ``Django`` and ``django-mptt`` are no
  longer pinned to exact versions.


[25.9.0] 2025-09-18
+++++++++++++++++++

Fixed
~~~~~
* ``ContextParamsMiddleware`` reads the POST parameters only on POST requests, so GET requests no longer set the
  context params twice.


[25.7.0] 2025-07-16
+++++++++++++++++++

Added
~~~~~
* ``ContextParams.get_user()``, ``get_checksum()``, ``get_values_json_str()`` and ``set_values_json_str()``: read the
  user of the context, compute a checksum of the params, and serialize or restore them as JSON. Model instances are
  stored by primary key.
* The ``cxpr_info`` view also prints the JSON values and the checksum.


[25.5.0] 2025-05-28
+++++++++++++++++++

Added
~~~~~
* ``get_filter(relations_limit=None)`` accepts an explicit list of paths, so a caller can filter along other
  relations than ``Meta.relations_limit``. The signature of ``DALTreeManager.get_filter`` is aligned.


[25.4.1] 2025-04-28
+++++++++++++++++++

Fixed
~~~~~
* ``relations_limit`` was appended to Django ``Meta.DEFAULT_NAMES`` on every import because of a wrong check. It is now
  registered once.


[25.4.0] 2025-04-14
+++++++++++++++++++

Fixed
~~~~~
* Typo in the ``PermissionDenied`` message of ``BaseSendFileView``.


[25.2.1] 2025-02-21
+++++++++++++++++++

Changed
~~~~~~~
* Internal changes only (documentation build configuration).


[25.2.0] 2025-02-05
+++++++++++++++++++

Changed
~~~~~~~
* Django pinned to 5.1.5 in the requirements files (``setup.py`` took them as install requirements).


[25.1.0] 2025-01-13
+++++++++++++++++++

Changed
~~~~~~~
* Internal changes only (wording of docstrings).


[24.12.0] 2024-12-17
++++++++++++++++++++

Changed
~~~~~~~
* Internal changes only: code reformatted with black and isort, pre-commit configuration, Sphinx documentation job on
  GitLab, updated translation catalogs and cleanup of unused imports.


[24.11.1] 2024-11-27
++++++++++++++++++++

Changed
~~~~~~~
* Internal changes only (version bump).


[24.11.0] 2024-11-27
++++++++++++++++++++

Changed
~~~~~~~
* Requirements pinned to ``Django==5.1.2`` and ``django-mptt==0.16.0``.
* ``setup.py`` no longer imports ``pip`` internals to read the requirements, so building works with recent ``pip``.


[24.10.0] 2024-10-03
++++++++++++++++++++

Changed
~~~~~~~
* Internal changes only (documentation configuration).


[24.8.0] 2024-08-26
+++++++++++++++++++

Changed
~~~~~~~
* ``check_permission`` returns the 403 response object instead of raising it. Callers ignore the returned value, so
  with this release the model permission checks stop denying access (fixed in 26.7.0, where it raises
  ``PermissionDenied``).


[24.3.2] 2024-03-20
+++++++++++++++++++

Changed
~~~~~~~
* Internal changes only (version bump).


[24.3.1] 2024-03-12
+++++++++++++++++++

Changed
~~~~~~~
* Documentation of the JWT helpers improved, type hints added to ``decode_jwt`` and the key settings documented as
  ``pathlib.Path`` or bytes.


[24.3.0] 2024-03-08
+++++++++++++++++++

Added
~~~~~
* JWT authorization between projects. ``encode_jwt(request, audience, ...)`` signs the user and session of the issuer
  with an RSA private key (RS512), and ``decode_jwt(request)`` validates it on the audience project. Keys come from
  the new setting ``DJANGO_DAL_RSA_KEYS`` (``local.private``, ``local.passphrase`` and ``remotes.public``, with
  wildcards on the issuer). Requires ``pyjwt`` and ``cryptography``.
* ``authorize()`` checks the JWT first and copies the issuer session values into the new session, without overwriting
  the authentication keys. If no JWT is sent the behavior is unchanged.


[24.1.0] 2024-01-17
+++++++++++++++++++

Changed
~~~~~~~
* Internal changes only (version bump).


[24.0.0] 2024-01-03
+++++++++++++++++++

Fixed
~~~~~
* ``get_filter()`` and ``check_permission()`` no longer fail when the manager has no model (``model is None``).


[23.3.1] 2023-03-24
+++++++++++++++++++

Added
~~~~~
* ``django_dal.db.postgres.aggregates.ArrayToString``: aggregate for PostgreSQL ``ARRAY_TO_STRING``.


[23.3.0] 2023-03-15
+++++++++++++++++++

Fixed
~~~~~
* ``django.contrib.gis`` is imported only if it is in ``INSTALLED_APPS``. Without it ``DALModel`` is based on the plain
  ``django.db.models.Model``, so the package works without GDAL.


[23.2.0] 2023-02-08
+++++++++++++++++++

Fixed
~~~~~
* ``str()`` and ``repr()`` of ``ContextParams`` raised an error. They now list the params as ``name=value``.


[23.1.2] 2023-01-27
+++++++++++++++++++

Added
~~~~~
* Translation catalogs for the django-mptt messages (ca, de, el, en, es, fr, it). The translations are still empty.


[23.1.1] 2023-01-26
+++++++++++++++++++

Changed
~~~~~~~
* Internal changes only (version bump).


[23.1.0] 2023-01-04
+++++++++++++++++++

Fixed
~~~~~
* Basic authentication in ``authorize()``: the user was never authenticated (the header username was passed to
  ``login``). It now calls ``authenticate()`` and refuses inactive users with the message ``User is not active``.


[2.1.0] 2022-12-14
++++++++++++++++++

Added
~~~~~
* Add request post

Changes
~~~~~~~
* Optimizations


[2.0.0] 2022-11-28
++++++++++++++++++

Fixes
~~~~~
* Generic fixes


[1.0.0] 2021-03-02
++++++++++++++++++

Added
~~~~~
* First release on PyPI.
