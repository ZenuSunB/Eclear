"""Deterministic equality saturation for the arithmetic fixtures (exact rationals)."""
import ast
from dataclasses import dataclass
from fractions import Fraction
import string

from .egraph import EGraph, ENode


PROGRAMS = {
    "G01": "(y*3)/3", "G02": "out(y*3, (y*3)/3)", "G03": "(6/3)*3",
    "G04": "out(2*3, 6/3)", "G05": "(y*1)+0", "G06": "-(-y)",
    "G07": "out(-y, -(-y))", "G08": "out(2*3, 6/3, 4*5, 20/5)",
    "G09": "((y*3)/3)*((6/3)*3)", "G10": "out((2*3)+y, (6/3)*y)",
    "G11": "((y/2)*2)*1", "G12": "out(-(-(y*3)), ((y*3)/3)+0)",
}
SYMBOL = {"add": "+", "mul": "*", "div": "/"}
LEAVES = {"num", "var"}


def parse(program):
    """Return the ordered output terms. Only the outermost call may be out."""
    def term(expr):
        if isinstance(expr, ast.Name) and expr.id in string.ascii_letters and len(expr.id) == 1:
            return ("var", expr.id)
        if isinstance(expr, ast.Constant) and type(expr.value) is int:
            return ("num", Fraction(expr.value))
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.USub):
            return ("neg", term(expr.operand))
        binary = {ast.Add: "add", ast.Mult: "mul", ast.Div: "div"}
        if isinstance(expr, ast.BinOp) and type(expr.op) in binary:
            return (binary[type(expr.op)], term(expr.left), term(expr.right))
        raise ValueError("Unsupported expression in " + program)

    expr = ast.parse(program.strip(), mode="eval").body
    if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
            and expr.func.id == "out" and expr.args and not expr.keywords):
        return tuple(term(arg) for arg in expr.args)
    return (term(expr),)


def evaluate(node, constants):
    op = node[0]
    if op == "num":
        return node[1]
    if op == "var" or any(constants[c] is None for c in node[1:]):
        return None
    x = constants[node[1]]
    if op == "neg":
        return -x
    y = constants[node[2]]
    if op == "add":
        return x + y
    if op == "mul":
        return x * y
    return x / y if y else None


class Engine:
    def __init__(self):
        self.parent = []
        self.nodes = {}
        self.hashcons = {}

    def find(self, i):
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a, b):
        a, b = sorted((self.find(a), self.find(b)))
        if a == b:
            return False
        self.parent[b] = a
        return True

    def intern(self, node):
        if node not in self.hashcons:
            i = len(self.parent)
            self.parent.append(i)
            self.nodes[i] = {node}
            self.hashcons[node] = i
        return self.hashcons[node]

    def insert(self, term):
        if term[0] in LEAVES:
            return self.intern(term)
        return self.intern((term[0], *(self.insert(child) for child in term[1:])))

    def rebuild(self):
        while True:
            owners, groups = {}, {}
            merged = False
            for c in sorted(self.nodes):
                for node in sorted(self.nodes[c]):
                    if node[0] not in LEAVES:
                        node = (node[0], *(self.find(child) for child in node[1:]))
                    owner = self.find(c)
                    if node in owners:
                        merged |= self.union(owner, owners[node])
                    owners[node] = owner
                    groups.setdefault(owner, set()).add(node)
            if not merged:
                self.hashcons, self.nodes = owners, groups
                return

    def constants(self):
        values = dict.fromkeys(sorted(self.nodes))
        while True:
            changed = False
            for c in sorted(self.nodes):
                for node in sorted(self.nodes[c]):
                    value = evaluate(node, values)
                    if value is not None:
                        if values[c] is None:
                            values[c] = value
                            changed = True
                        elif values[c] != value:
                            raise ValueError("Inconsistent constants in one e-class")
            if not changed:
                return values

    def matches(self, commute):
        values = self.constants()
        unions, additions = set(), set()
        for c in sorted(self.nodes):
            for node in sorted(self.nodes[c]):
                op = node[0]
                if op in LEAVES:
                    continue
                value = evaluate(node, values)
                if value is not None:
                    additions.add((c, ("num", value)))
                x = node[1]
                if op == "neg":
                    for inner in sorted(self.nodes[x]):
                        if inner[0] == "neg":
                            unions.add((c, inner[1]))
                    continue
                y = node[2]
                if (op == "mul" and values[y] == 1) or (op == "add" and values[y] == 0):
                    unions.add((c, x))
                if op in ("mul", "div") and values[y] not in (None, 0):
                    opposite = "mul" if op == "div" else "div"
                    for inner in sorted(self.nodes[x]):
                        if inner[0] == opposite and inner[2] == y:
                            unions.add((c, inner[1]))
                if commute and op in ("add", "mul"):
                    additions.add((c, (op, y, x)))
        return additions, unions

    def representatives(self):
        """Minimize term tree size, then lexicographic fully parenthesized spelling."""
        best = {}
        while True:
            changed = False
            for c in sorted(self.nodes):
                for node in sorted(self.nodes[c]):
                    op = node[0]
                    if op in LEAVES:
                        candidate = (1, str(node[1]))
                    elif all(b in best for b in node[1:]):
                        args = [best[b][1] for b in node[1:]]
                        term = ("(-" + args[0] + ")" if op == "neg" else
                                "(" + SYMBOL[op].join(args) + ")")
                        candidate = (1 + sum(best[b][0] for b in node[1:]), term)
                    else:
                        continue
                    if c not in best or candidate < best[c]:
                        best[c] = candidate
                        changed = True
            if not changed:
                return {c: best[c][1] for c in sorted(self.nodes)}

    def export(self, outputs):
        ids = sorted(self.nodes)
        names = {c: f"e{i}" for i, c in enumerate(ids)}
        reps = {names[c]: t for c, t in self.representatives().items()}
        nodes = []
        for c in ids:
            for j, node in enumerate(sorted(self.nodes[c])):
                op = node[0]
                leaf = op in LEAVES
                nodes.append(ENode(f"{names[c]}.{j}", names[c], str(node[1]) if leaf else op,
                                   () if leaf else tuple(names[b] for b in node[1:])))
        roots = tuple(names[self.find(c)] for c in outputs)
        root = roots[0]
        if len(roots) > 1:
            root = "out"
            nodes.append(ENode(root, root, root, roots))
            reps[root] = "out(" + ", ".join(reps[c] for c in roots) + ")"
        return EGraph(reps, nodes, root), reps


@dataclass
class Saturation:
    graph: EGraph
    representatives: dict
    rounds: int
    node_limit_hit: bool
    saturated: bool


def saturate(program, rules="base", max_rounds=10, node_limit=500):
    if rules not in ("base", "base+comm"):
        raise ValueError(rules)
    engine = Engine()
    outputs = tuple(engine.insert(term) for term in parse(program))
    if len(engine.hashcons) > node_limit:
        raise ValueError("Input already exceeds the e-node limit")
    hit = len(engine.hashcons) == node_limit
    rounds, fixed = 0, False
    while not hit and rounds < max_rounds:
        rounds += 1
        additions, unions = engine.matches(rules == "base+comm")
        for owner, node in sorted(additions):
            unions.add((owner, engine.intern(node)))
            if len(engine.hashcons) == node_limit:
                hit = True
                break
        changed = False
        for a, b in sorted(unions):
            changed |= engine.union(a, b)
        engine.rebuild()
        if not changed and not hit:
            fixed = True
            break
    graph, reps = engine.export(outputs)
    return Saturation(graph, reps, rounds, hit, fixed)
