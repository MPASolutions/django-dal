"""
Models used by the test suite.

Tenant and Node have their own row filter. The other models reach the one of
Tenant through ``relations_limit``, along a foreign key, a chain of them, a many
to many or a reverse relation, as the host projects do. Order and OrderRow are
not filtered by the context: their rows are asked for a given user.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from mptt.fields import TreeForeignKey

from django_dal.managers import DALManager, DALUserManager
from django_dal.models import DALModel, DALMPTTModel
from django_dal.mptt_managers import DALTreeManager
from django_dal.params import cxpr


class TenantManager(DALManager):
    """The tenant row filter: a user sees the tenants he is member of."""

    def get_filter(self, relations_limit=None):
        if cxpr.user is None:
            return Q()
        return Q(members=cxpr.user)

    def get_own_filter(self, user, scope=None):
        if user is None or not user.is_authenticated:
            return Q()
        return Q(members=user)


class OldSignatureManager(DALManager):
    """Manager whose get_queryset predates the ignore_filters argument."""

    def get_queryset(self):
        return super().get_queryset()


class NodeManager(DALTreeManager):
    """Tree manager with its own tenant row filter."""

    def get_filter(self, relations_limit=None):
        if cxpr.user is None:
            return Q()
        return Q(tenant__members=cxpr.user)


class OldSignatureNodeManager(NodeManager):
    """Tree manager whose get_queryset predates the ignore_filters argument."""

    def get_queryset(self):
        return super().get_queryset()


class NotAQManager(models.Manager):
    """Manager whose get_filter does not return a Q."""

    def get_filter(self):
        return "members"


class Tenant(DALModel):
    """The tenant, with its own row filter."""

    name = models.CharField(max_length=50)
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="tenants")

    objects = TenantManager()

    def __str__(self):
        return self.name


class Region(DALModel):
    """Filtered through a reverse relation."""

    name = models.CharField(max_length=50)

    class Meta:
        relations_limit = ["farms"]


class Farm(DALModel):
    """Filtered through a foreign key to the tenant."""

    name = models.CharField(max_length=50)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    region = models.ForeignKey(Region, null=True, blank=True, on_delete=models.SET_NULL, related_name="farms")

    objects = DALManager()
    old_signature = OldSignatureManager()

    class Meta:
        relations_limit = ["tenant"]


class Plot(DALModel):
    """Filtered through a chain of foreign keys."""

    name = models.CharField(max_length=50)
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE)

    class Meta:
        relations_limit = ["farm"]


class Tag(DALModel):
    """Filtered through a many to many."""

    name = models.CharField(max_length=50)
    tenants = models.ManyToManyField(Tenant, blank=True)

    class Meta:
        relations_limit = ["tenants"]


class Note(DALModel):
    """Declares relations_limit as a string instead of a list."""

    text = models.CharField(max_length=50)
    tenant = models.ForeignKey(Tenant, null=True, blank=True, on_delete=models.CASCADE)

    class Meta:
        relations_limit = "tenant"


class Document(DALModel):
    """Points to a model whose manager has no get_filter, and holds a file."""

    title = models.CharField(max_length=50)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    file = models.FileField(upload_to="docs", blank=True)

    class Meta:
        relations_limit = ["owner"]


class Contract(DALModel):
    """Points to the tenant, but relations_limit only loops back to itself."""

    name = models.CharField(max_length=50)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    previous = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        relations_limit = ["previous"]


class Job(DALModel):
    """Filtered through two alternative paths to the tenant: the one that owns the job or the one that does it."""

    name = models.CharField(max_length=50)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    executor = models.ForeignKey(Tenant, null=True, blank=True, on_delete=models.SET_NULL, related_name="executed")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        relations_limit = [("tenant", "executor")]


class Order(models.Model):
    """Outside the context filter: filtered on request, by the tenant that cashes it or the one that carries it out."""

    name = models.CharField(max_length=50)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    executor = models.ForeignKey(Tenant, null=True, blank=True, on_delete=models.SET_NULL, related_name="carried_out")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    objects = DALUserManager()

    class Meta:
        relations_limit = [("tenant", "executor")]
        relations_limit_scopes = {"accounts": ["tenant"]}


class OrderRow(models.Model):
    """Filtered on request through its order, whose paths depend on the scope."""

    name = models.CharField(max_length=50)
    order = models.ForeignKey(Order, on_delete=models.CASCADE)

    objects = DALUserManager()

    class Meta:
        relations_limit = ["order"]


class Ledger(models.Model):
    """Plain model outside the DAL that points to the tenant, with a get_filter its manager never applies."""

    name = models.CharField(max_length=50)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)

    objects = NotAQManager()


class Legacy(models.Model):
    """Plain model outside the DAL."""

    name = models.CharField(max_length=50)

    objects = NotAQManager()


class LegacyLink(DALModel):
    """Points to a model whose get_filter does not return a Q."""

    legacy = models.ForeignKey(Legacy, on_delete=models.CASCADE)

    class Meta:
        relations_limit = ["legacy"]


class Node(DALMPTTModel):
    """Tree of the tree operations, filtered by its own manager."""

    name = models.CharField(max_length=50)
    tenant = models.ForeignKey(Tenant, null=True, blank=True, on_delete=models.CASCADE)
    parent = TreeForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")

    objects = NodeManager()
    old_signature = OldSignatureNodeManager()

    def __str__(self):
        return self.name


class LimitedNode(DALMPTTModel):
    """Tree filtered through relations_limit, as DALModel is."""

    name = models.CharField(max_length=50)
    tenant = models.ForeignKey(Tenant, null=True, blank=True, on_delete=models.CASCADE)
    parent = TreeForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")

    class Meta:
        relations_limit = ["tenant"]


class SpecialNode(Node):
    """Multi table child of a tree, with a manager of its own."""

    note = models.CharField(max_length=50, blank=True)

    objects = NodeManager()


class ProxyNode(Node):
    """Proxy of a tree."""

    class Meta:
        proxy = True


class OrderedNode(DALMPTTModel):
    """Tree with order_insertion_by."""

    name = models.CharField(max_length=50)
    parent = TreeForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")

    class MPTTMeta:
        order_insertion_by = ["name"]

    def __str__(self):
        return self.name


class Item(models.Model):
    """Related rows counted by add_related_count."""

    node = models.ForeignKey(Node, on_delete=models.CASCADE, related_name="items")
    nodes = models.ManyToManyField(Node, blank=True, related_name="tagged_items")
