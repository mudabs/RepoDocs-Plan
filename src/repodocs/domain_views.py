"""Deterministic backend views per domain (#119): controllers, services, repositories and tables of each package.

For every Spring Boot service, classes are grouped by the first package segment below the service's base package
(``com.eventshare.api.media`` is the ``media`` domain). Two kinds of diagram are produced, both from System IR facts:

- ``domains.mmd``: one box per domain with its counts, and an edge wherever a class of one domain receives a class of
  another through its constructor or a field (the count is on the edge);
- ``domain-<service>-<domain>.mmd``: one domain in layers, controllers to services to repositories to tables, with
  dependencies on other domains drawn as small stubs.

Repository to table links go through the repository's entity and the entity's table mapping. The mapping is an
inferred fact (by JPA table name), so those edges are dashed. Every node and edge cites its evidence.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field
from typing import Any

from .common import scrub, sha256_text

MAP_ARTIFACT = "domains.mmd"
DETAIL_PREFIX = "domain-"
LAYERS = (("controller", "Controllers"), ("service", "Services"), ("component", "Components"), ("repository", "Repositories"))
SHARED_DOMAINS = {"(root)", "common", "config", "configuration", "shared", "util", "utils", "support", "infrastructure"}
MAX_DETAIL_NODES = 60
MIN_MAP_DEPENDENCIES = 2


def _quoted(value: str) -> str:
    return scrub(value).replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")


def _key(prefix: str, identity: str) -> str:
    return f"{prefix}_{sha256_text(identity)[:10]}"


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "root"


def _count(count: int, noun: str) -> str:
    plural = {"entity": "entities", "repository": "repositories", "dependency": "dependencies", "class": "classes"}.get(noun, noun + "s")
    return f"{count} {noun if count == 1 else plural}"


@dataclass
class _Domain:
    name: str
    classes: list[dict[str, Any]] = field(default_factory=list)


def detail_name(service_name: str, domain: str) -> str:
    return f"{DETAIL_PREFIX}{_slug(service_name)}-{_slug(domain)}.mmd"


def render_domain_views(ir: dict[str, Any]) -> dict[str, str]:
    """``{file name: Mermaid}`` for every Spring Boot service with classes; empty when there is none."""

    return _build(ir)[0]


def domain_facts(ir: dict[str, Any]) -> dict[str, Any]:
    """The domain map as data for the architecture model's context (#128), from the same build as ``domains.mmd``.

    Each domain node names its service's application node (``application``, the system-view key) and the directory its
    classes live in (``root``). Each edge is every constructor or field dependency from one domain to another, with
    its count; all are observed, so all are solid, including the weak ones the drawn map leaves out. Links to shared and
    configuration packages are left out: those packages are listed but are not components of their own.
    """

    return _build(ir)[1]


def _build(ir: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:

    nodes = {node["id"]: node for node in ir["nodes"]}
    evidence = {item["id"]: item for item in ir.get("evidence", [])}
    services = sorted((node for node in nodes.values() if node["type"] == "service" and node["attributes"].get("framework") == "Spring Boot"
                       and node["attributes"].get("base_package")), key=lambda item: item["id"])
    classes = [node for node in nodes.values() if node["type"] == "class"]

    def ref(evidence_id: str) -> str:
        item = evidence.get(evidence_id)
        if not item:
            return evidence_id
        location = f"{item['repository_id']}:{item['path']}"
        if item.get("kind") == "span":
            location += f":{item['line_start']}-{item['line_end']}"
        return location

    def refs(evidence_ids: Any) -> str:
        return ", ".join(sorted({ref(i) for i in evidence_ids})) or "none"

    endpoints: dict[str, int] = {}
    depends: list[dict[str, Any]] = []
    entity_of: dict[str, tuple[str, list[str]]] = {}
    tables_of: dict[str, list[tuple[str, list[str]]]] = {}
    for relationship in ir["relationships"]:
        if relationship["type"] == "exposes":
            endpoints[relationship["source"]] = endpoints.get(relationship["source"], 0) + 1
        elif relationship["type"] == "depends_on" and nodes.get(relationship["source"], {}).get("type") == "class" \
                and nodes.get(relationship["target"], {}).get("type") == "class":
            if (relationship.get("attributes") or {}).get("via") == "repository-entity":
                entity_of[relationship["source"]] = (relationship["target"], relationship["evidence_ids"])
            else:
                depends.append(relationship)
        elif relationship["type"] == "maps_to" and nodes.get(relationship["target"], {}).get("type") == "table":
            tables_of.setdefault(relationship["source"], []).append((relationship["target"], relationship["evidence_ids"]))

    artifacts: dict[str, str] = {}
    facts: dict[str, Any] = {"nodes": [], "edges": []}
    map_lines = ["flowchart LR", "    %% Backend domains: classes grouped by package below each service's base package (deterministic)."]
    any_domain = False
    for service in services:
        base = service["attributes"]["base_package"]
        domains: dict[str, _Domain] = {}
        domain_of: dict[str, str] = {}
        for node in classes:
            package = node["attributes"].get("package", "")
            if node["attributes"].get("repository_id") != service["attributes"].get("repository_id"):
                continue
            if package != base and not package.startswith(base + "."):
                continue
            name = package[len(base) + 1:].split(".")[0] if package != base else "(root)"
            domains.setdefault(name, _Domain(name)).classes.append(node)
            domain_of[node["id"]] = name
        if not domains:
            continue
        any_domain = True

        def tables_for(repository_id: str) -> list[tuple[str, list[str]]]:
            entity = entity_of.get(repository_id)
            if entity is None:
                return []
            return [(table, entity[1] + mapping) for table, mapping in tables_of.get(entity[0], [])]

        service_key = _key("svc", service["id"])
        map_lines.append(f'    subgraph {service_key}["{_quoted(service["name"] + " domains")}"]')
        domain_keys = {name: _key("dom", f"{service['id']}:{name}") for name in domains}
        shared = sorted(name for name in domains if name in SHARED_DOMAINS)
        for name in sorted(name for name in domains if name not in SHARED_DOMAINS) + (["__shared__"] if shared else []) + shared:
            if name == "__shared__":
                map_lines.append(f'        subgraph {_key("shared", service["id"])}["Shared and configuration packages"]')
                continue
            members = domains[name].classes
            by_kind = {kind: sum(1 for item in members if item["attributes"].get("stereotype") == kind)
                       for kind in ("controller", "service", "repository")}
            table_ids = {table for item in members if item["attributes"].get("stereotype") == "repository" for table, _ in tables_for(item["id"])}
            parts = [name]
            for kind in ("controller", "service", "repository"):
                if by_kind[kind]:
                    parts.append(_count(by_kind[kind], kind))
            endpoint_count = sum(endpoints.get(item["id"], 0) for item in members)
            if endpoint_count:
                parts.append(_count(endpoint_count, "endpoint"))
            if table_ids:
                parts.append(_count(len(table_ids), "table"))
            if len(parts) == 1:
                parts.append(_count(len(members), "class"))
            shape = ("([", "])") if name in SHARED_DOMAINS else ("[", "]")
            map_lines.append(f'        {domain_keys[name]}{shape[0]}"{_quoted(" · ".join(parts))}"{shape[1]}')
            map_lines.append(f"        %% evidence {domain_keys[name]}: {refs(i for item in members for i in item.get('evidence_ids', []))}")
            files = sorted({evidence[i]["path"] for item in members for i in item.get("evidence_ids", []) if i in evidence})
            directories = {posixpath.dirname(path) for path in files}
            facts["nodes"].append({
                "id": domain_keys[name], "kind": "domain", "name": name, "summary": " · ".join(parts),
                "repository_id": service["attributes"].get("repository_id", ""), "application": _key("app", service["id"]),
                "root": posixpath.commonpath(sorted(directories)) if directories else "", "shared": name in SHARED_DOMAINS,
            })
        if shared:
            map_lines.append("        end")
        map_lines.append("    end")
        crossing: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for relationship in depends:
            source, target = domain_of.get(relationship["source"]), domain_of.get(relationship["target"])
            if source is None or target is None or source == target:
                continue
            crossing.setdefault((source, target), []).append(relationship)
        for (source, target), found in sorted(crossing.items()):
            # Every dependency is cited; only stronger links between feature domains are drawn, to keep the map readable.
            map_lines.append(f"    %% evidence {domain_keys[source]} -> {domain_keys[target]}: {refs(i for r in found for i in r['evidence_ids'])}")
            if source not in SHARED_DOMAINS and target not in SHARED_DOMAINS:  # shared packages are not components (#128)
                facts["edges"].append({"id": f"{domain_keys[source]}->{domain_keys[target]}", "source": domain_keys[source],
                                       "target": domain_keys[target], "basis": "solid", "kinds": ["depends-on"],
                                       "label": _count(len(found), "dependency")})
            if source in SHARED_DOMAINS or target in SHARED_DOMAINS or len(found) < MIN_MAP_DEPENDENCIES:
                continue
            map_lines.append(f'    {domain_keys[source]} -->|"{_count(len(found), "dependency")}"| {domain_keys[target]}')

        # One detail diagram per domain that has more than configuration in it.
        for name in sorted(domains):
            members = domains[name].classes
            layered = [item for item in members if item["attributes"].get("stereotype") in dict(LAYERS)]
            if not layered:
                continue
            ids = {item["id"] for item in layered}
            keys = {item["id"]: _key("cls", item["id"]) for item in layered}
            lines = ["flowchart LR", f"    %% Domain {_quoted(name)} of {_quoted(service['name'])}: layers from controllers to tables (deterministic)."]
            for kind, title in LAYERS:
                group = sorted((item for item in layered if item["attributes"].get("stereotype") == kind), key=lambda item: item["name"])
                if not group:
                    continue
                lines.append(f'    subgraph layer_{kind}["{title}"]')
                for item in group[:MAX_DETAIL_NODES]:
                    label = item["name"] + (f" · {_count(endpoints[item['id']], 'endpoint')}" if endpoints.get(item["id"]) else "")
                    lines.append(f'        {keys[item["id"]]}["{_quoted(label)}"]')
                    lines.append(f"        %% evidence {keys[item['id']]}: {refs(item.get('evidence_ids', []))}")
                lines.append("    end")
            table_edges: list[tuple[str, str, list[str]]] = []
            for item in layered:
                if item["attributes"].get("stereotype") == "repository":
                    for table, cited in tables_for(item["id"]):
                        table_edges.append((item["id"], table, cited))
            if table_edges:
                lines.append('    subgraph layer_tables["Tables"]')
                for table in sorted({table for _, table, _ in table_edges}, key=lambda t: nodes[t]["name"]):
                    lines.append(f'        {_key("tbl", table)}[("{_quoted(nodes[table]["name"])}")]')
                    lines.append(f"        %% evidence {_key('tbl', table)}: {refs(nodes[table].get('evidence_ids', []))}")
                lines.append("    end")
            stubs: dict[str, str] = {}
            edge_lines: list[str] = []
            stub_targets: dict[str, set[str]] = {}
            shared_uses: dict[str, set[str]] = {}
            shared_cited: list[str] = []
            seen_edges: dict[tuple[str, str], list[str]] = {}
            for relationship in sorted(depends, key=lambda r: r["id"]):
                source, target = relationship["source"], relationship["target"]
                if source not in ids:
                    continue
                if target in ids:
                    target_key = keys[target]
                elif target in domain_of and domain_of[target] in SHARED_DOMAINS:
                    shared_uses.setdefault(domain_of[target], set()).add(nodes[target]["name"])
                    shared_cited.extend(relationship["evidence_ids"])
                    continue
                elif target in domain_of:
                    target_key = stubs.setdefault(domain_of[target], _key("ext", f"{name}:{domain_of[target]}"))
                else:
                    continue
                if target not in ids:
                    stub_targets.setdefault(domain_of[target], set()).add(nodes[target]["name"])
                seen_edges.setdefault((keys[source], target_key), []).extend(relationship["evidence_ids"])
            for (source_key, target_key), cited in sorted(seen_edges.items()):
                edge_lines.append(f"    %% evidence {source_key} -> {target_key}: {refs(cited)}")
                edge_lines.append(f"    {source_key} --> {target_key}")
            for source, table, cited in sorted(table_edges, key=lambda item: (keys[item[0]], item[1])):
                edge_lines.append(f"    %% evidence {keys[source]} -> {_key('tbl', table)}: {refs(cited)}")
                edge_lines.append(f'    {keys[source]} -.->|"entity table (inferred)"| {_key("tbl", table)}')
            if stubs:
                lines.append('    subgraph other_domains["Other domains"]')
                for other, stub_key in sorted(stubs.items()):
                    used = sorted(stub_targets.get(other, ()))
                    lines.append(f'        {stub_key}(["{_quoted(other + ": " + ", ".join(used[:3]) + (f" +{len(used) - 3}" if len(used) > 3 else ""))}"])')
                lines.append("    end")
            lines.extend(edge_lines)
            if shared_uses:
                used = "; ".join(f"{other}: {', '.join(sorted(names))}" for other, names in sorted(shared_uses.items()))
                lines.append(f"    %% Also uses shared packages, not drawn: {_quoted(used)}")
                lines.append(f"    %% evidence shared-packages: {refs(shared_cited)}")
            artifacts[detail_name(service["name"], name)] = "\n".join(lines) + "\n"
    if any_domain:
        map_lines.append(f"    %% Edges: {MIN_MAP_DEPENDENCIES} or more constructor or field dependencies between feature domains. Weaker links and links to shared packages are cited above and drawn in each domain's detail view.")
        artifacts[MAP_ARTIFACT] = "\n".join(map_lines) + "\n"
    return artifacts, facts
