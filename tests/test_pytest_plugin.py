"""The fixture of django_dal.pytest_plugin, loaded by the conftest of the suite as a project would."""

import pytest
from django.contrib.auth.models import User
from tests import conftest

from django_dal.params import cxpr

pytestmark = pytest.mark.django_db


def test_clean_context_comes_from_the_plugin(request):
    """The suite defines no reset of its own: the autouse fixture is the one of the package."""
    assert not hasattr(conftest, "clean_context")
    assert "clean_context" in request.fixturenames
    assert request.getfixturevalue("clean_context") is None


def test_context_is_left_dirty_by_a_test(as_user):
    """Fill the context as a request would, for the next test to find it clean."""
    as_user(User.objects.create_user(username="left-over"), anno=2020)
    assert cxpr.user.username == "left-over"


def test_context_is_clean_after_a_dirty_test():
    """The values set by the test above are gone."""
    assert cxpr.user is None
    assert cxpr.anno is None
