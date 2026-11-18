"""
Tests for DALTreeManager and DALTreeQuerySet.

DALTreeManager is a copy of the django-mptt TreeManager with the DAL row filter
on top. Every tree operation is therefore run twice on the same forest, once by
the DAL manager and once by the mptt manager of the model, and the two forests
must come out identical and different from the starting one. A few outcomes are
also written by hand, so that a defect shared with mptt would not go unnoticed.
"""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from mptt.exceptions import CantDisableUpdates, InvalidMove
from mptt.signals import node_moved
from tests.testapp.models import Item, LimitedNode, Node, OrderedNode, ProxyNode, SpecialNode, Tenant

from django_dal.models import DALMPTTModel
from django_dal.mptt_managers import DALTreeManager

pytestmark = pytest.mark.django_db

FOREST = [
    "r1 1 1 12 0 -",
    "a1 1 2 7 1 r1",
    "a11 1 3 4 2 a1",
    "a12 1 5 6 2 a1",
    "a2 1 8 9 1 r1",
    "a3 1 10 11 1 r1",
    "r2 2 1 6 0 -",
    "b1 2 2 5 1 r2",
    "b11 2 3 4 2 b1",
    "r3 3 1 2 0 -",
]


def shape(model=Node):
    """Every node as 'name tree_id lft rght level parent', in tree order."""
    rows = []
    for node in model._base_manager.order_by("tree_id", "lft").select_related("parent"):
        parent = node.parent.name if node.parent_id else "-"
        rows.append("{} {} {} {} {} {}".format(node.name, node.tree_id, node.lft, node.rght, node.level, parent))
    return rows


def get(name, model=Node):
    """Node read again from the database, with fresh tree fields."""
    return model._base_manager.get(name=name)


def outcome(manager_name, operation):
    """Forest after the operation run by the given manager, rolled back afterwards."""
    with transaction.atomic():
        operation(getattr(Node, manager_name))
        result = shape()
        transaction.set_rollback(True)
    return result


def assert_same_as_mptt(operation):
    """The DAL manager and the mptt one must turn the forest into the same new forest."""
    dal = outcome("objects", operation)
    assert dal == outcome("_tree_manager", operation)
    assert dal != FOREST
    return dal


@pytest.fixture
def forest(db):
    """Three trees of FOREST, the first two owned by the tenants north and south."""
    north = Tenant._base_manager.create(name="north")
    south = Tenant._base_manager.create(name="south")
    tenants = {"r1": north, "a1": north, "a11": north, "a12": south, "a2": north, "a3": north}
    tenants.update({"r2": south, "b1": south, "b11": south})
    parents = {"a1": "r1", "a11": "a1", "a12": "a1", "a2": "r1", "a3": "r1", "b1": "r2", "b11": "b1"}
    for name in ["r1", "a1", "a11", "a12", "a2", "a3", "r2", "b1", "b11", "r3"]:
        parent = get(parents[name]) if name in parents else None
        Node.objects.create(name=name, parent=parent, tenant=tenants.get(name))
    assert shape() == FOREST
    return {"north": north, "south": south}


def test_queryset_is_ordered_as_the_tree(forest):
    names = list(Node.objects.values_list("name", flat=True))
    assert names == ["r1", "a1", "a11", "a12", "a2", "a3", "r2", "b1", "b11", "r3"]


def test_row_filter_follows_relations_limit(forest, make_user, as_user):
    alice = make_user("alice", perms=["testapp.view_node"])
    forest["north"].members.add(alice)
    as_user(alice)
    assert list(Node.objects.values_list("name", flat=True)) == ["r1", "a1", "a11", "a2", "a3"]
    assert Node.objects.all(ignore_filters=True).count() == 10
    assert list(Node.old_signature.all().values_list("name", flat=True)) == ["r1", "a1", "a11", "a2", "a3"]


def test_reading_without_view_permission_is_denied(forest, make_user, as_user):
    as_user(make_user("nobody"))
    with pytest.raises(PermissionDenied, match="testapp.view_node"):
        Node.objects.all()


def test_save_and_delete_need_the_permissions(forest, make_user, as_user):
    as_user(make_user("nobody"))
    with pytest.raises(PermissionDenied, match="testapp.add_node"):
        Node(name="new").save()
    node = get("r3")
    with pytest.raises(PermissionDenied, match="testapp.change_node"):
        node.save()
    with pytest.raises(PermissionDenied, match="testapp.delete_node"):
        node.delete()

    as_user(make_user("admin", perms=["testapp.add_node", "testapp.change_node", "testapp.delete_node"]))
    Node(name="new").save()
    node.name = "renamed"
    node.save()
    assert get("new").delete() == (1, {"testapp.Node": 1})
    assert shape()[-1] == "renamed 3 1 2 0 -"
    assert not Node._base_manager.filter(name="new").exists()


def test_tree_model_with_relations_limit_is_filtered(forest, make_user, as_user):
    north = forest["north"]
    LimitedNode._base_manager.create(name="mine", tenant=north, tree_id=1, lft=1, rght=2, level=0)
    LimitedNode._base_manager.create(name="theirs", tenant=forest["south"], tree_id=2, lft=1, rght=2, level=0)
    alice = make_user("alice", perms=["testapp.view_limitednode"])
    north.members.add(alice)
    as_user(alice)
    assert list(LimitedNode.objects.values_list("name", flat=True)) == ["mine"]
    assert LimitedNode.objects.get_filter(relations_limit=[]) == Q()
    assert LimitedNode.objects.get_filter() == Q(tenant__members=alice)


def test_queryset_descendants_of_contiguous_and_separate_siblings(forest):
    contiguous = Node.objects.filter(name__in=["a1", "a2"])
    names = Node.objects.get_queryset_descendants(contiguous).values_list("name", flat=True)
    assert list(names) == ["a11", "a12"]
    names = Node.objects.get_queryset_descendants(contiguous, include_self=True).values_list("name", flat=True)
    assert list(names) == ["a1", "a11", "a12", "a2"]

    apart = Node.objects.filter(name__in=["a1", "a3"])
    names = Node.objects.get_queryset_descendants(apart, include_self=True).values_list("name", flat=True)
    assert list(names) == ["a1", "a11", "a12", "a3"]

    separate = Node.objects.filter(name__in=["a11", "a2", "b1", "a3"])
    names = Node.objects.get_queryset_descendants(separate, include_self=True).values_list("name", flat=True)
    assert list(names) == ["a11", "a2", "a3", "b1", "b11"]


def test_queryset_ancestors(forest):
    nodes = Node.objects.filter(name__in=["a11", "a12", "b11"])
    assert list(Node.objects.get_queryset_ancestors(nodes).values_list("name", flat=True)) == ["r1", "a1", "r2", "b1"]
    names = Node.objects.get_queryset_ancestors(Node.objects.filter(name="a12"), include_self=True)
    assert list(names.values_list("name", flat=True)) == ["r1", "a1", "a12"]


def test_queryset_relatives_of_an_empty_queryset(forest):
    assert Node.objects.get_queryset_descendants(Node.objects.none()).count() == 0


def test_queryset_relatives_keep_the_row_filter(forest, make_user, as_user):
    alice = make_user("alice", perms=["testapp.view_node"])
    forest["north"].members.add(alice)
    as_user(alice)
    names = Node.objects.get_queryset_descendants(Node.objects.filter(name="a1")).values_list("name", flat=True)
    assert list(names) == ["a11"]


def test_dal_queryset_descendants_and_ancestors(forest):
    assert list(Node.objects.filter(name="r2").get_descendants().values_list("name", flat=True)) == ["b1", "b11"]
    assert list(Node.objects.filter(name="b11").get_ancestors().values_list("name", flat=True)) == ["r2", "b1"]


def test_dal_queryset_descendants_keep_the_row_filter(forest, make_user, as_user):
    Node.objects.create(name="c1", parent=get("a12"), tenant=forest["north"])
    alice = make_user("alice", perms=["testapp.view_node"])
    forest["north"].members.add(alice)
    as_user(alice)
    assert list(Node.objects.filter(name="a1").get_descendants().values_list("name", flat=True)) == ["a11", "c1"]
    assert list(Node.objects.filter(name="c1").get_ancestors().values_list("name", flat=True)) == ["r1", "a1"]
    queryset = Node.objects.filter(name="a1")
    as_user(make_user("nobody"))
    with pytest.raises(PermissionDenied, match="testapp.view_node"):
        queryset.get_descendants()


def test_root_node_and_root_nodes(forest):
    assert Node.objects.root_node(2).name == "r2"
    assert list(Node.objects.root_nodes().values_list("name", flat=True)) == ["r1", "r2", "r3"]


def test_mptt_filter_and_update_translate_the_field_names(forest):
    assert list(Node.objects._mptt_filter(level=2).values_list("name", flat=True)) == ["a11", "a12", "b11"]
    queryset = Node.objects.filter(name="r3")
    assert Node.objects._mptt_filter(queryset, tree_id=3).get().name == "r3"
    assert Node.objects._mptt_update(queryset, level=5) == 1
    assert get("r3").level == 5
    assert Node.objects._mptt_update(level=0) == 10


@pytest.mark.parametrize(
    "position, expected",
    [
        ("first-child", ["a1 1 2 9 1 r1", "new 1 3 4 2 a1", "a11 1 5 6 2 a1"]),
        ("last-child", ["a1 1 2 9 1 r1", "a11 1 3 4 2 a1", "a12 1 5 6 2 a1", "new 1 7 8 2 a1"]),
        ("left", ["new 1 2 3 1 r1", "a1 1 4 9 1 r1"]),
        ("right", ["a12 1 5 6 2 a1", "new 1 8 9 1 r1", "a2 1 10 11 1 r1"]),
    ],
)
def test_insert_node_next_to_a_child(forest, position, expected):
    Node.objects.insert_node(Node(name="new"), get("a1"), position=position, save=True)
    result = shape()
    assert result[0] == "r1 1 1 14 0 -"
    for row in expected:
        assert row in result
    assert assert_same_as_mptt(
        lambda manager: manager.insert_node(Node(name="new"), get("a1"), position=position, save=True)
    )


@pytest.mark.parametrize("position", ["left", "right", "first-child", "last-child"])
def test_insert_node_next_to_a_root(forest, position):
    assert_same_as_mptt(lambda manager: manager.insert_node(Node(name="new"), get("r2"), position=position, save=True))


def test_insert_node_as_new_root(forest):
    node = Node.objects.insert_node(Node(name="new"), None, save=True)
    assert (node.tree_id, node.lft, node.rght, node.level, node.parent) == (4, 1, 2, 0, None)
    assert shape()[-1] == "new 4 1 2 0 -"


def test_insert_node_without_save_only_prepares_the_node(forest):
    node = Node.objects.insert_node(Node(name="new"), get("r3"), position="last-child", refresh_target=False)
    assert node.pk is None
    assert (node.tree_id, node.lft, node.rght, node.level) == (3, 2, 3, 1)
    assert shape()[-1] == "r3 3 1 4 0 -"


def test_insert_node_already_saved_raises(forest):
    with pytest.raises(ValueError, match="Cannot insert a node which has already been saved"):
        Node.objects.insert_node(get("a2"), get("r3"))


def test_insert_node_with_invalid_position_raises(forest):
    with pytest.raises(ValueError, match="An invalid position was given: middle"):
        Node.objects.insert_node(Node(name="new"), get("a1"), position="middle")


def test_insert_node_under_a_cached_parent_loop_raises(forest):
    a1 = get("a1")
    a11 = get("a11")
    a1.parent = a11
    a11.parent = a1
    with pytest.raises(InvalidMove):
        Node.objects._post_insert_update_cached_parent_right(a11, 2)


@pytest.mark.parametrize("position", ["first-child", "last-child", "left", "right"])
@pytest.mark.parametrize(
    "node, target",
    [
        ("a3", "a1"),
        ("a1", "a3"),
        ("a11", "a3"),
        ("a2", "a12"),
        ("a12", "b1"),
        ("r3", "a1"),
        ("r2", "a2"),
        ("b1", "a11"),
    ],
)
def test_move_node_same_as_mptt(forest, node, target, position):
    assert_same_as_mptt(lambda manager: manager.move_node(get(node), get(target), position))


@pytest.mark.parametrize(
    "node, target, position",
    [
        ("a2", "r2", "left"),
        ("a2", "r2", "right"),
        ("a1", "r1", "left"),
        ("r3", "r1", "left"),
        ("r1", "r3", "right"),
        ("r1", "r3", "left"),
        ("r3", "r1", "right"),
        ("a1", None, "last-child"),
    ],
)
def test_move_node_among_roots_same_as_mptt(forest, node, target, position):
    assert_same_as_mptt(lambda manager: manager.move_node(get(node), get(target) if target else None, position))


def test_move_child_within_tree_by_hand(forest):
    Node.objects.move_node(get("a3"), get("a1"), "first-child")
    assert shape()[:7] == [
        "r1 1 1 12 0 -",
        "a1 1 2 9 1 r1",
        "a3 1 3 4 2 a1",
        "a11 1 5 6 2 a1",
        "a12 1 7 8 2 a1",
        "a2 1 10 11 1 r1",
        "r2 2 1 6 0 -",
    ]


def test_move_child_to_another_tree_by_hand(forest):
    Node.objects.move_node(get("a1"), get("r3"), "last-child")
    assert shape() == [
        "r1 1 1 6 0 -",
        "a2 1 2 3 1 r1",
        "a3 1 4 5 1 r1",
        "r2 2 1 6 0 -",
        "b1 2 2 5 1 r2",
        "b11 2 3 4 2 b1",
        "r3 3 1 8 0 -",
        "a1 3 2 7 1 r3",
        "a11 3 3 4 2 a1",
        "a12 3 5 6 2 a1",
    ]


def test_move_root_under_a_node_by_hand(forest):
    Node.objects.move_node(get("r2"), get("r3"), "first-child")
    assert shape()[-4:] == ["r3 3 1 8 0 -", "r2 3 2 7 1 r3", "b1 3 3 6 2 r2", "b11 3 4 5 3 b1"]


def test_move_child_to_root_by_hand(forest):
    Node.objects.move_node(get("b1"), None)
    assert shape()[6:] == ["r2 2 1 2 0 -", "r3 3 1 2 0 -", "b1 4 1 4 0 -", "b11 4 2 3 1 b1"]


def test_move_root_next_to_a_root_by_hand(forest):
    Node.objects.move_node(get("r3"), get("r1"), "left")
    assert [row for row in shape() if row.startswith("r")] == ["r3 1 1 2 0 -", "r1 2 1 12 0 -", "r2 3 1 6 0 -"]


@pytest.mark.parametrize(
    "node, target, position",
    [
        ("r2", "r3", "left"),
        ("r2", "r1", "right"),
        ("r1", None, "last-child"),
    ],
)
def test_move_node_already_in_place_changes_nothing(forest, node, target, position):
    Node.objects.move_node(get(node), get(target) if target else None, position)
    assert shape() == FOREST


def test_move_node_sends_node_moved(forest):
    received = []

    def receiver(sender, instance, target, position, **kwargs):
        """Record the signal."""
        received.append((sender, instance.name, target.name, position))

    node_moved.connect(receiver)
    try:
        Node.objects.move_node(get("a2"), get("b1"), "first-child")
    finally:
        node_moved.disconnect(receiver)
    assert received == [(Node, "a2", "b1", "first-child")]


@pytest.mark.parametrize(
    "node, target, position, message",
    [
        ("a1", "a1", "last-child", "A node may not be made a child of itself."),
        ("a1", "a11", "first-child", "A node may not be made a child of any of its descendants."),
        ("a1", "a1", "left", "A node may not be made a sibling of itself."),
        ("a1", "a12", "right", "A node may not be made a sibling of any of its descendants."),
        ("r2", "r2", "first-child", "A node may not be made a child of itself."),
        ("r2", "b11", "last-child", "A node may not be made a child of any of its descendants."),
        ("r2", "r2", "left", "A node may not be made a sibling of itself."),
    ],
)
def test_move_node_invalid_moves_raise(forest, node, target, position, message):
    with pytest.raises(InvalidMove, match=message):
        Node.objects.move_node(get(node), get(target), position)
    assert shape() == FOREST


@pytest.mark.parametrize("node, target", [("a2", "a1"), ("a2", "b1")])
def test_move_node_with_invalid_position_raises(forest, node, target):
    with pytest.raises(ValueError, match="An invalid position was given: middle"):
        Node.objects.move_node(get(node), get(target), "middle")


@pytest.mark.parametrize("node", ["a2", "r2"])
def test_make_sibling_of_root_with_invalid_position_raises(forest, node):
    with pytest.raises(ValueError, match="An invalid position was given: middle"):
        Node.objects._make_sibling_of_root_node(get(node), get("r1"), "middle")


def test_close_gap_shifts_the_following_nodes(forest):
    Node.objects._close_gap(2, 7, 1)
    assert shape()[:6] == [
        "r1 1 1 10 0 -",
        "a1 1 2 7 1 r1",
        "a11 1 3 4 2 a1",
        "a12 1 5 6 2 a1",
        "a2 1 6 7 1 r1",
        "a3 1 8 9 1 r1",
    ]


def test_rebuild_restores_a_corrupted_forest(forest):
    Node._base_manager.update(lft=0, rght=0, level=9, tree_id=7)
    Node.objects.rebuild()
    assert shape() == FOREST


def test_rebuild_follows_order_insertion_by(db):
    for name in ["c", "a", "b"]:
        OrderedNode.objects.create(name=name)
    OrderedNode.objects.create(name="z", parent=get("a", OrderedNode))
    OrderedNode.objects.create(name="y", parent=get("a", OrderedNode))
    OrderedNode._base_manager.update(lft=0, rght=0, level=9, tree_id=7)
    OrderedNode.objects.rebuild()
    assert shape(OrderedNode) == ["a 1 1 6 0 -", "y 1 2 3 1 a", "z 1 4 5 1 a", "b 2 1 2 0 -", "c 3 1 2 0 -"]


def test_partial_rebuild_restores_one_tree(forest):
    Node._base_manager.filter(tree_id=2).update(lft=0, rght=0, level=9)
    Node.objects.partial_rebuild(2)
    assert shape() == FOREST


def test_partial_rebuild_follows_order_insertion_by(db):
    root = OrderedNode.objects.create(name="root")
    OrderedNode.objects.create(name="b", parent=root)
    OrderedNode.objects.create(name="a", parent=root)
    OrderedNode._base_manager.update(lft=0, rght=0)
    OrderedNode.objects.partial_rebuild(1)
    assert shape(OrderedNode) == ["root 1 1 6 0 -", "a 1 2 3 1 root", "b 1 4 5 1 root"]


def test_partial_rebuild_of_a_missing_tree_does_nothing(forest):
    assert Node.objects.partial_rebuild(9) is None
    assert shape() == FOREST


def test_partial_rebuild_of_a_tree_with_two_roots_raises(forest):
    Node._base_manager.filter(name="r3").update(tree_id=2)
    with pytest.raises(RuntimeError, match="More than one root node with tree_id 2"):
        Node.objects.partial_rebuild(2)


def test_build_tree_nodes_as_new_tree(forest):
    data = {"name": "x", "children": [{"name": "x1", "children": [{"name": "x11"}]}, {"name": "x2"}]}
    records = Node.objects.build_tree_nodes(data)
    assert [(n.name, n.tree_id, n.lft, n.rght, n.level) for n in records] == [
        ("x", 4, 1, 8, 0),
        ("x1", 4, 2, 5, 1),
        ("x11", 4, 3, 4, 2),
        ("x2", 4, 6, 7, 1),
    ]


@pytest.mark.parametrize(
    "position, expected_record, expected_target",
    [
        ("first-child", ("x", 2, 3, 4, 2), "b1 2 2 7 1 r2"),
        ("last-child", ("x", 2, 5, 6, 2), "b1 2 2 7 1 r2"),
        ("left", ("x", 2, 2, 3, 1), "b1 2 4 7 1 r2"),
        ("right", ("x", 2, 6, 7, 1), "b1 2 2 5 1 r2"),
    ],
)
def test_build_tree_nodes_next_to_a_target(forest, position, expected_record, expected_target):
    target = get("b1")
    parent_id = target.pk if position.endswith("child") else target.parent_id
    records = Node.objects.build_tree_nodes({"name": "x", "parent_id": parent_id}, target=target, position=position)
    assert [(n.name, n.tree_id, n.lft, n.rght, n.level) for n in records] == [expected_record]
    assert shape()[0] == "r1 1 1 12 0 -"
    assert "r2 2 1 8 0 -" in shape()
    assert expected_target in shape()
    Node.objects.bulk_create(records)
    assert expected_record in [(n.name, n.tree_id, n.lft, n.rght, n.level) for n in Node._base_manager.all()]


def test_add_related_count_by_foreign_key(forest):
    for name in ["a1", "a11", "a11", "b1"]:
        Item.objects.create(node=get(name))
    queryset = Node.objects.add_related_count(Node.objects.all(), Item, "node", "items_here")
    assert {n.name: n.items_here for n in queryset if n.items_here} == {"a1": 1, "a11": 2, "b1": 1}
    queryset = Node.objects.add_related_count(Node.objects.all(), Item, "node", "items_below", cumulative=True)
    assert {n.name: n.items_below for n in queryset if n.items_below} == {
        "r1": 3,
        "a1": 3,
        "a11": 2,
        "r2": 1,
        "b1": 1,
    }


def test_add_related_count_by_many_to_many(forest):
    first = Item.objects.create(node=get("r3"))
    first.nodes.add(get("a11"), get("b11"))
    Item.objects.create(node=get("r3")).nodes.add(get("a11"))
    queryset = Node.objects.add_related_count(Node.objects.all(), Item, "nodes", "tagged")
    assert {n.name: n.tagged for n in queryset if n.tagged} == {"a11": 2, "b11": 1}
    queryset = Node.objects.add_related_count(Node.objects.all(), Item, "nodes", "tagged", cumulative=True)
    assert {n.name: n.tagged for n in queryset if n.tagged} == {"r1": 2, "a1": 2, "a11": 2, "r2": 1, "b1": 1, "b11": 1}


def test_disable_mptt_updates_leaves_the_tree_alone(forest):
    with Node.objects.disable_mptt_updates():
        with Node.objects.disable_mptt_updates():
            Node.objects.create(name="loose", parent=get("a2"))
        assert Node._mptt_updates_enabled is False
    assert Node._mptt_updates_enabled is True
    assert shape() == FOREST[:5] + ["loose 1 9 10 2 a2"] + FOREST[5:]


def test_disable_mptt_updates_on_abstract_proxy_and_child_models_raises(forest):
    manager = DALTreeManager()
    manager.model = DALMPTTModel
    with pytest.raises(CantDisableUpdates, match="it's an abstract model"):
        with manager.disable_mptt_updates():
            pass
    with pytest.raises(CantDisableUpdates, match="it's a proxy model"):
        with ProxyNode.objects.disable_mptt_updates():
            pass
    with pytest.raises(CantDisableUpdates, match="it doesn't contain the mptt fields"):
        with SpecialNode.objects.disable_mptt_updates():
            pass


def insert_delayed(manager):
    """Insert under nested delay_mptt_updates, checking nothing moves before the end."""
    with manager.delay_mptt_updates():
        with manager.delay_mptt_updates():
            manager.insert_node(Node(name="new"), get("b11"), position="left", save=True)
        assert Node._mptt_is_tracking is True
        assert "r2 2 1 6 0 -" in shape()


def test_delay_mptt_updates_rebuilds_the_modified_trees_at_the_end(forest):
    result = assert_same_as_mptt(insert_delayed)
    assert result[6:] == ["r2 2 1 8 0 -", "b1 2 2 7 1 r2", "b11 2 3 4 2 b1", "new 2 5 6 2 b1", "r3 3 1 2 0 -"]
    assert Node._mptt_is_tracking is False
    assert Node._mptt_updates_enabled is True


def test_delay_mptt_updates_closes_the_gap_left_by_a_move(forest):
    expected = outcome("objects", lambda manager: manager.move_node(get("a12"), get("b1"), "last-child"))
    with Node.objects.delay_mptt_updates():
        Node.objects.move_node(get("a12"), get("b1"), "last-child")
    assert shape() == expected


def test_delay_mptt_updates_discards_the_tracking_on_error(forest):
    with pytest.raises(RuntimeError):
        with Node.objects.delay_mptt_updates():
            Node.objects.insert_node(Node(name="new"), get("b11"), position="left", save=True)
            raise RuntimeError
    assert Node._mptt_is_tracking is False
    assert Node._mptt_updates_enabled is True
    assert "r2 2 1 6 0 -" in shape()


def test_move_node_with_instances_loaded_before_another_move(forest):
    stale = get("a3")
    target = get("b1")
    Node.objects.move_node(get("a1"), get("r3"), "last-child")
    Node.objects.move_node(stale, target, "last-child")
    assert shape() == [
        "r1 1 1 4 0 -",
        "a2 1 2 3 1 r1",
        "r2 2 1 8 0 -",
        "b1 2 2 7 1 r2",
        "b11 2 3 4 2 b1",
        "a3 2 5 6 2 b1",
        "r3 3 1 8 0 -",
        "a1 3 2 7 1 r3",
        "a11 3 3 4 2 a1",
        "a12 3 5 6 2 a1",
    ]


def test_move_node_with_a_target_loaded_before_another_move(forest):
    def both_moves(manager):
        manager.move_node(get("a11"), get("r2"), "first-child")
        manager.move_node(get("a3"), get("b1"), "last-child")

    expected = outcome("objects", both_moves)
    stale = get("b1")
    Node.objects.move_node(get("a11"), get("r2"), "first-child")
    Node.objects.move_node(get("a3"), stale, "last-child")
    assert shape() == expected


def test_tree_writes_see_the_trees_outside_the_filter(forest, make_user, as_user):
    alice = make_user("alice", perms=["testapp.view_node", "testapp.add_node", "testapp.change_node"])
    forest["north"].members.add(alice)
    as_user(alice)
    node = Node.objects.insert_node(Node(name="new", tenant=forest["north"]), None, save=True)
    assert node.tree_id == 4
    Node.objects.insert_node(Node(name="first", tenant=forest["north"]), get("r1"), "left", save=True)
    assert [row for row in shape() if row.endswith(" -")] == [
        "first 1 1 2 0 -",
        "r1 2 1 12 0 -",
        "r2 3 1 6 0 -",
        "r3 4 1 2 0 -",
        "new 5 1 2 0 -",
    ]
    with pytest.raises(ValueError, match="already been saved"):
        Node.objects.insert_node(get("b1"), get("r1"))

    Node._base_manager.update(lft=0, rght=0, level=9, tree_id=7)
    Node.objects.rebuild()
    south = ["r2 2 1 6 0 -", "b1 2 2 5 1 r2", "b11 2 3 4 2 b1"]
    assert [row for row in shape() if row.split()[0] in ("r2", "b1", "b11")] == south
    Node._base_manager.filter(tree_id=2).update(lft=0, rght=0)
    Node.objects.partial_rebuild(2)
    assert [row for row in shape() if row.split()[0] in ("r2", "b1", "b11")] == south
    assert list(Node.objects.root_nodes().values_list("name", flat=True)) == ["r1", "new", "first"]


def test_mptt_update_without_queryset_writes_every_row(forest, make_user, as_user):
    alice = make_user("alice", perms=["testapp.view_node", "testapp.change_node"])
    forest["north"].members.add(alice)
    as_user(alice)
    assert Node.objects._mptt_update(level=0) == 10


def test_child_model_delegates_to_the_tree_model_manager(forest):
    assert SpecialNode.objects._base_manager is Node._tree_manager
    roots = SpecialNode.objects.root_nodes()
    assert roots.model is Node
    assert list(roots.values_list("name", flat=True)) == ["r1", "r2", "r3"]
    assert Node.objects._base_manager is None


def test_proxy_model_reads_the_same_rows(forest):
    assert list(ProxyNode.objects.root_nodes().values_list("name", flat=True)) == ["r1", "r2", "r3"]
