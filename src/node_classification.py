"""Describe dead nodes using the original alternatives and the post-LD root projection."""
from collections import Counter
from typing import NamedTuple


class LDOrigin(NamedTuple):
    ld_self: int
    ld_pair: int
    ld_other: int
    ld_top_ops: str


def ld_origin(graph, local, *, operator_counts=None):
    """Partition exact LD and optionally accumulate the full operator histogram."""
    # required[N] contains the children common to *all original* alternatives in N.
    # Empty classes do not establish a forced return.
    required = {}
    for owner, choices in graph.by_owner.items():
        if not choices:
            continue
        common = set(choices[0].children)
        for node in choices[1:]:
            if not common:
                break
            common.intersection_update(node.children)
        if common:
            required[owner] = common

    self_count = pair_count = other_count = 0
    operators = Counter()
    for node in graph.nodes.values():
        kept = node.label in local.nodes
        if node.owner in node.children:
            assert not kept, ("self retained", node.label)
            self_count += 1
        elif any(node.owner in required.get(child, ()) for child in node.children):
            assert not kept, ("forced pair retained", node.label)
            pair_count += 1
        elif kept:
            continue
        else:
            other_count += 1
        operators[node.operator] += 1
    assert self_count + pair_count + other_count == len(graph.nodes) - len(local.nodes)
    if operator_counts is not None:
        operator_counts.update(operators)
    top = sorted(operators.items(), key=lambda item: (-item[1], item[0]))[:3]
    return LDOrigin(self_count, pair_count, other_count, ";".join(f"{op}:{n}" for op, n in top))


def _reachable_classes(graph):
    seen, todo = {graph.root}, [graph.root]
    while todo:
        for node in graph.by_owner[todo.pop()]:
            for child in node.children:
                if child not in seen:
                    seen.add(child)
                    todo.append(child)
    return seen


def unreachable_nodes(local):
    """Count all nodes with an unreachable owner in the projection after local pruning."""
    seen = _reachable_classes(local)
    return sum(len(nodes) for owner, nodes in local.by_owner.items() if owner not in seen)


def rcd_unreachable(local, final):
    """Count the exact RCD subset whose owners are unreachable before root pruning."""
    seen = _reachable_classes(local)
    count = 0
    for owner, nodes in local.by_owner.items():
        if owner not in seen:
            assert not final.by_owner[owner], ("unreachable owner retained", owner)
            count += len(nodes)
    assert count <= len(local.nodes) - len(final.nodes)
    return count
