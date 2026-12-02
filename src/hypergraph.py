"""Labelled directed B-hypergraph and least-fixed-point B-visit."""
from collections import defaultdict, deque
from dataclasses import dataclass

SOURCE = object()  # cannot collide with a class name such as "s"


@dataclass(frozen=True)
class Hyperarc:
    label: str
    tail: tuple
    head: str


class BHypergraph:
    def __init__(self, graph):
        self.vertices = {SOURCE, *graph.classes}
        self.direct_self = set()
        self.arcs = []
        self.consumers = defaultdict(list)
        for node in graph.nodes.values():
            if node.owner in node.children:
                self.direct_self.add(node.label)
                continue
            tail = tuple(dict.fromkeys(node.children)) or (SOURCE,)
            index = len(self.arcs)
            self.arcs.append(Hyperarc(node.label, tail, node.owner))
            for child in tail:
                self.consumers[child].append(index)

    def reachable(self, forbidden=None):
        """B-reachability with no generation of the optional forbidden head."""
        reached = {SOURCE}
        todo = deque([SOURCE])
        missing = [len(arc.tail) for arc in self.arcs]
        while todo:
            child = todo.popleft()
            for i in self.consumers.get(child, ()):
                missing[i] -= 1
                if missing[i] == 0:
                    head = self.arcs[i].head
                    if head != forbidden and head not in reached:
                        reached.add(head)
                        todo.append(head)
        return reached
