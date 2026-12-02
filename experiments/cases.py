"""Deterministic structural fixtures and a seeded random generator."""
from random import Random

from src.egraph import EGraph, ENode


def build(rules, root="R"):
    nodes = (ENode(label, owner, label, tuple(children))
             for owner, choices in rules.items() for label, children in choices)
    return EGraph(rules, nodes, root)


def pairs(k):
    rules = {"R": [("r", tuple(c for i in range(k) for c in (f"A{i}", f"B{i}")))]}
    for i in range(k):
        rules[f"A{i}"] = [(f"a{i}", ()), (f"f{i}", (f"B{i}",))]
        rules[f"B{i}"] = [(f"b{i}", ()), (f"g{i}", (f"A{i}",))]
    return build(rules)


def named_cases():
    a = [("a", ()), ("f", ("B",))]
    b = [("b", ()), ("g", ("A",))]
    return {
        "LD cycle": build({"R": [("r", "AB")], "A": a, "B": b[1:]}),
        "RCD cycle": build({"R": [("r", "B")], "A": a, "B": b}),
        "Residual cycle": build({"R": [("r", "AB")], "A": a, "B": b}),
        "AND dependency": build({"R": [("r", "ABC")], "A": [("a", ()), ("f", "BC")],
                                 "B": b, "C": [("h", "A")]}),
        "Shared diamond": build({"R": [("r", "AB")], "A": [("u", "X")], "B": [("v", "X")],
                                 "X": [("x", ()), ("y", ())]}),
        **{f"{k} pairs": pairs(k) for k in (2, 3, 4)},
    }


def _random_case(seed, max_classes):
    rng = Random(seed)
    classes = tuple(f"C{i}" for i in range(rng.randint(2, max_classes)))
    nodes = []
    for c in classes:
        for j in range(rng.randint(1, 3)):
            arity = rng.randrange(3)
            children = tuple(rng.choice(classes) for _ in range(arity))
            label = f"{c}.{j}"
            nodes.append(ENode(label, c, label, children))
    return EGraph(classes, nodes, classes[0])


def random_case(seed):
    return _random_case(seed, 6)


def random_case_v2(seed):
    return _random_case(seed, 8)


def _ring_rules(length, kind, prefix="A", label_prefix=""):
    classes = tuple(f"{prefix}{i}" for i in range(1, length + 1))
    rules = {}
    for i, owner in enumerate(classes, 1):
        choices = []
        if kind != "ld" or i == 1:
            choices.append((f"{label_prefix}a{i}", ()))
        choices.append((f"{label_prefix}f{i}", (classes[i % length],)))
        rules[owner] = choices
    return rules, classes[:1] if kind == "rcd" else classes


def _ring(length, kind):
    rules, children = _ring_rules(length, kind)
    return build({"R": [("r", children)], **rules})


def ld_ring(length):
    return _ring(length, "ld")


def rcd_ring(length):
    return _ring(length, "rcd")


def tcf_ring(length):
    return _ring(length, "tcf")


def and_width(width):
    children = tuple(f"B{i}" for i in range(1, width + 1))
    rules = {"R": [("r", ("A",) + children)], "A": [("a", ()), ("f", children)]}
    for i, owner in enumerate(children, 1):
        choices = [(f"b{i}", ())] if i < width else []
        rules[owner] = choices + [(f"g{i}", ("A",))]
    return build(rules)


def dag_ladder(depth):
    rules = {"R": [("r", (f"X{depth}",))], "X0": [("x0", ()), ("y0", ())]}
    for i in range(1, depth + 1):
        child = f"X{i-1}"
        rules[f"X{i}"] = [(f"p{i}", (child, child)), (f"q{i}", (child,))]
    return build(rules)


def mixed(length):
    rules, children = {}, []
    for kind, prefix in (("ld", "L"), ("rcd", "Q"), ("tcf", "T")):
        part, roots = _ring_rules(length, kind, prefix, prefix)
        rules.update(part)
        children.extend(roots)
    return build({"R": [("r", children)], **rules})


FAMILIES = ((ld_ring, range(2, 7)), (rcd_ring, range(2, 7)), (tcf_ring, range(2, 7)),
            (pairs, range(1, 6)), (and_width, range(1, 6)), (dag_ladder, range(1, 6)),
            (mixed, range(2, 5)))
