"""
Pytest fixtures for the projects that use the package.

Not loaded by default: name it in the root ``conftest.py`` of the project with
``pytest_plugins = ["django_dal.pytest_plugin"]``.
"""

from collections.abc import Iterator

import pytest

from django_dal.params import get_context_params


@pytest.fixture(autouse=True)
def clean_context() -> Iterator[None]:
    """
    Reset the context params around every test.

    The middleware clears the context on the way in only, so the user of the last request of a test would
    filter the queries of the next one and the suite would depend on the order of the tests.
    """
    get_context_params().set_to_none()
    yield
    get_context_params().set_to_none()
