"""Shared fixtures for the django-dal test suite."""

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import Group, Permission, User
from tests.testapp.models import Farm, Plot, Tenant

from django_dal.params import get_context_params


@pytest.fixture(autouse=True)
def clean_context():
    """The middleware clears the context on the way in only: reset it around every test."""
    get_context_params().set_to_none()
    yield
    get_context_params().set_to_none()


@pytest.fixture
def as_user():
    """Put a user in the context, as the middleware does after the login."""

    def _set(user, **values):
        """Set the user and the other values given, clearing the rest."""
        get_context_params().set({"user": user, **values})
        return user

    return _set


@pytest.fixture
def make_user(db):
    """User with the given ``app_label.codename`` permissions, reloaded to drop the permission cache."""

    def _make(username, perms=(), groups=(), **kwargs):
        """Create the user with permissions and groups."""
        user = User.objects.create_user(username=username, password="pw", **kwargs)
        for perm in perms:
            app_label, codename = perm.split(".")
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
        for name in groups:
            user.groups.add(Group.objects.get_or_create(name=name)[0])
        return User.objects.get(pk=user.pk)

    return _make


@pytest.fixture
def tenants(db, make_user):
    """Two tenants with one member each, two farms and two plots per tenant."""
    alice = make_user("alice", perms=["testapp.view_farm", "testapp.view_plot", "testapp.view_tenant"])
    bob = make_user("bob", perms=["testapp.view_farm", "testapp.view_plot", "testapp.view_tenant"])
    north = Tenant._base_manager.create(name="north")
    south = Tenant._base_manager.create(name="south")
    north.members.add(alice)
    south.members.add(bob)
    farms = {}
    for tenant in (north, south):
        for index in (1, 2):
            farm = Farm._base_manager.create(name="{}-farm{}".format(tenant.name, index), tenant=tenant)
            farms[farm.name] = farm
            Plot._base_manager.create(name="{}-plot".format(farm.name), farm=farm)
    return {"alice": alice, "bob": bob, "north": north, "south": south, "farms": farms}


@pytest.fixture(scope="session")
def key_pair():
    """RSA key pair of the issuer project, private key protected by a passphrase."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.BestAvailableEncryption(b"secret"),
    )
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return {"key": key, "private": private, "public": public}
