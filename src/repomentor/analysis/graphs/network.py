"""Build, query, and export directed NetworkX graphs with source evidence."""

from collections.abc import Iterable
from typing import Literal

import networkx as nx

from repomentor.core.errors import AnalysisError
from repomentor.core.models import (
    DEPENDENCY_KINDS,
    Centrality,
    Edge,
    GraphReport,
    Relationship,
    Symbol,
)


def build_graphs(
    symbols: Iterable[Symbol],
    relationships: Iterable[Relationship],
) -> tuple[nx.DiGraph, nx.DiGraph]:
    modules, calls = nx.DiGraph(), nx.DiGraph()
    for symbol in symbols:
        if symbol.kind == "module":
            modules.add_node(symbol.id)
        calls.add_node(symbol.id)
    for relation in relationships:
        if relation.status != "resolved":
            continue
        ref = relation.reference
        if ref.kind == "call":
            graph, source = calls, ref.owner_id
        elif ref.kind in DEPENDENCY_KINDS:
            graph, source = modules, f"{ref.location.path}::<module>"
        else:
            continue
        for target in relation.targets:
            if not graph.has_edge(source, target):
                graph.add_edge(source, target, evidence=[])
            graph[source][target]["evidence"].append(ref)
    return modules, calls


def export_graph(graph: nx.DiGraph) -> GraphReport:
    nodes = tuple(sorted(graph))
    components = tuple(
        sorted(tuple(sorted(group)) for group in nx.strongly_connected_components(graph))
    )
    degrees = nx.degree_centrality(graph)
    return GraphReport(
        nodes=nodes,
        edges=tuple(
            Edge(source=source, target=target, evidence=tuple(graph[source][target]["evidence"]))
            for source, target in sorted(graph.edges)
        ),
        strongly_connected_components=components,
        cyclic_components=tuple(
            group for group in components if len(group) > 1 or graph.has_edge(group[0], group[0])
        ),
        centrality=tuple(
            Centrality(
                node=node,
                in_degree=int(graph.in_degree(node)),
                out_degree=int(graph.out_degree(node)),
                degree_centrality=degrees[node],
            )
            for node in nodes
        ),
    )


def query_graph(
    graph: GraphReport,
    node: str,
    direction: Literal["upstream", "downstream"],
    *,
    transitive: bool = False,
) -> tuple[str, ...]:
    network = nx.DiGraph()
    network.add_nodes_from(graph.nodes)
    network.add_edges_from((edge.source, edge.target) for edge in graph.edges)
    if node not in network:
        raise AnalysisError("Graph node is absent. Use an exact node ID from the report.")
    if direction == "upstream":
        found = nx.ancestors(network, node) if transitive else network.predecessors(node)
    else:
        found = nx.descendants(network, node) if transitive else network.successors(node)
    return tuple(sorted(found))
