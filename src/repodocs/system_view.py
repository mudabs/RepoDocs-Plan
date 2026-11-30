"""Deterministic system view: applications, data stores and external services, drawn only from System IR facts (#118).

Every node and edge comes from an extracted fact and carries its evidence:

- applications are the detected services (Spring Boot, React with its toolchain);
- data stores are detected databases, linked to an application by its datasource configuration (observed) or by entity
  to table mappings (inferred);
- external services come from a small, reviewed catalog matched on dependency names, on what a module imports, and on
  configuration keys. A vendor is named only when a dependency or a configuration key names it; test-only libraries
  never match because the catalog lists production SDKs by exact name or prefix.

Nothing is inferred from file names or prose, and nothing here reads repository files: it projects the System IR.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .common import scrub, sha256_text
from .correlation import paths_match
from .urls import url_target

ARTIFACT = "system.mmd"


@dataclass(frozen=True)
class ExternalService:
    """One catalog entry. ``dependencies`` match a dependency name exactly, or as a prefix when they end in ':' or '/'."""

    key: str
    label: str
    dependencies: tuple[str, ...] = ()
    config_tokens: tuple[str, ...] = ()


# Reviewed catalog. Extend only with production SDKs and configuration tokens that name the service unambiguously.
CATALOG: tuple[ExternalService, ...] = (
    ExternalService("clerk", "Clerk (authentication)", ("@clerk/", "com.clerk:"), ("clerk",)),
    ExternalService("stripe", "Stripe (payments)", ("stripe", "@stripe/", "com.stripe:"), ("stripe",)),
    ExternalService(
        "object-storage", "S3-compatible object storage",
        ("software.amazon.awssdk:s3", "@aws-sdk/client-s3", "aws-sdk", "boto3", "com.amazonaws:aws-java-sdk-s3"),
        ("s3", "r2"),
    ),
    ExternalService("telemetry", "OpenTelemetry collector (telemetry)", ("io.opentelemetry:opentelemetry-exporter-", "@opentelemetry/exporter-"), ("otel",)),
    ExternalService("redis", "Redis", ("redis", "ioredis", "redis.clients:jedis", "org.springframework.boot:spring-boot-starter-data-redis"), ("redis",)),
    ExternalService("kafka", "Kafka", ("org.apache.kafka:kafka-clients", "org.springframework.kafka:spring-kafka", "kafkajs"), ("kafka",)),
    ExternalService("rabbitmq", "RabbitMQ", ("org.springframework.boot:spring-boot-starter-amqp", "amqplib"), ("rabbitmq",)),
    ExternalService("sentry", "Sentry (error tracking)", ("@sentry/", "io.sentry:"), ("sentry",)),
)
# A configuration token that names a specific vendor of a generic service.
VENDOR_TOKENS = {"object-storage": {"r2": "Cloudflare R2 (S3-compatible object storage)"}}
DATASOURCE_TOKENS = {"datasource"}

STRENGTH = {"imported": 3, "configured": 3, "called": 3, "mapped": 2, "called-by-pattern": 1, "declared": 1}
PLACEHOLDER = re.compile(r"\{[^{}/]*\}")
EDGE_LABELS = {"imported": "imports SDK", "configured": "configured", "declared": "declares dependency", "mapped": "maps entities to tables"}


@dataclass
class _Edge:
    source: str
    target: str
    kinds: set[str] = field(default_factory=set)
    evidence: set[str] = field(default_factory=set)
    detail: list[str] = field(default_factory=list)


def _tokens(key: str) -> set[str]:
    return {part for part in re.split(r"[.\-_\[\]]+", key.lower()) if part}


def _matches_dependency(entry: ExternalService, name: str) -> bool:
    return any(name.startswith(pattern) if pattern.endswith((":", "/", "-")) else name == pattern for pattern in entry.dependencies)


def _quoted(value: str) -> str:
    return scrub(value).replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")


def _key(prefix: str, identity: str) -> str:
    return f"{prefix}_{sha256_text(identity)[:10]}"


def _service_root(service: dict[str, Any], evidence: dict[str, dict[str, Any]]) -> str:
    """The directory a service's files live under: the package directory, or the path before ``/src/``."""

    directory = service["attributes"].get("package_directory")
    if isinstance(directory, str):
        return directory.strip("/")
    for evidence_id in service.get("evidence_ids", []):
        path = evidence.get(evidence_id, {}).get("path", "")
        if "/src/" in path:
            return path.split("/src/", 1)[0]
        if "/" in path:
            return path.rsplit("/", 1)[0]
    return ""


def _owner(path: str, repository: str, roots: list[tuple[str, str, str]]) -> str | None:
    """The service whose root is the longest prefix of ``path`` in the same repository."""

    best: tuple[int, str] | None = None
    for service_id, service_repository, root in roots:
        if service_repository != repository:
            continue
        if root == "" or path == root or path.startswith(root + "/"):
            if best is None or len(root) > best[0]:
                best = (len(root), service_id)
    return None if best is None else best[1]


def _normalized(path: str) -> str:
    """Whole-segment placeholders such as ``{id}`` or ``{encodeURIComponent(id)}`` written alike, for matching."""

    return "/".join("{p}" if PLACEHOLDER.fullmatch(segment) else segment for segment in path.rstrip("/").split("/")) or "/"


def _called_endpoints(request: dict[str, Any], endpoints: list[tuple[dict[str, Any], str]], owner: str) -> list[tuple[dict[str, Any], str]]:
    """Endpoints of other applications (already limited to the request's repository) whose method and path the request matches."""

    attributes = request["attributes"]
    target = url_target(attributes.get("url", ""), attributes.get("base_url"))
    if target is None or attributes.get("http_method") == "ANY" or (attributes.get("base_url_unresolved") and target[0] is None):
        return []
    path = _normalized(target[1])
    return [(endpoint, service) for endpoint, service in endpoints if service != owner
            and endpoint["attributes"].get("http_method") == attributes.get("http_method")
            and paths_match(path, _normalized(endpoint["attributes"].get("path", "")))]


def _count(count: int, noun: str) -> str:
    plural = {"entity": "entities"}.get(noun, noun + "s")
    return f"{count} {noun if count == 1 else plural}"


def _application_label(service: dict[str, Any], root: str, members: list[dict[str, Any]], exposes: dict[str, int]) -> str:
    attributes = service["attributes"]
    framework = attributes.get("framework", "service")
    toolchain = attributes.get("toolchain") or []
    if framework == "React" and "expo" in toolchain:
        kind = "React Native (Expo)"
    elif framework == "React" and "next" in toolchain:
        kind = "React (Next.js)"
    else:
        kind = framework
    counts = [
        ("endpoint", sum(exposes.get(item["id"], 0) for item in members)),
        ("entity", sum(1 for item in members if item["type"] == "class" and item["attributes"].get("stereotype") == "entity")),
        ("route", sum(1 for item in members if item["type"] == "route")),
        ("component", sum(1 for item in members if item["type"] == "component")),
    ]
    summary = ", ".join(_count(count, label) for label, count in counts if count)
    parts = [service["name"], kind] + ([f"{root}/"] if root else []) + ([summary] if summary else [])
    return " · ".join(parts)


def render_system_view(ir: dict[str, Any]) -> str | None:
    """The system view, or None when no application or data store was detected (nothing honest to draw)."""

    built = _build(ir)
    return None if built is None else built[0]


def system_facts(ir: dict[str, Any]) -> dict[str, Any] | None:
    """The same graph as data, for the architecture model's context (#122): the diagram and this never disagree.

    Nodes carry stable IDs (the diagram keys), kinds, names, and for applications their repository and root directory;
    data stores list the files their facts cite. Edges carry their basis (solid or dashed) and the kinds of evidence.
    """

    built = _build(ir)
    return None if built is None else built[1]


def _build(ir: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:

    nodes = {node["id"]: node for node in ir["nodes"]}
    evidence = {item["id"]: item for item in ir.get("evidence", [])}
    services = sorted((node for node in nodes.values() if node["type"] == "service"), key=lambda item: item["id"])
    databases = sorted((node for node in nodes.values() if node["type"] == "database"), key=lambda item: item["id"])
    if not services and not databases:
        return None

    contains: dict[str, list[str]] = {}
    exposes: dict[str, int] = {}
    for relationship in ir["relationships"]:
        if relationship["type"] == "contains":
            contains.setdefault(relationship["source"], []).append(relationship["target"])
        elif relationship["type"] == "exposes":
            exposes[relationship["source"]] = exposes.get(relationship["source"], 0) + 1

    def members(root_id: str) -> list[dict[str, Any]]:
        found, frontier, seen = [], [root_id], {root_id}
        while frontier:
            current = frontier.pop()
            for target in contains.get(current, []):
                if target not in seen and target in nodes:
                    seen.add(target)
                    found.append(nodes[target])
                    frontier.append(target)
        return found

    roots = [(service["id"], service["attributes"].get("repository_id", ""), _service_root(service, evidence)) for service in services]
    member_owner: dict[str, str] = {}
    for service in services:
        for member in members(service["id"]):
            member_owner.setdefault(member["id"], service["id"])
    table_database: dict[str, str] = {}
    for database in databases:
        for target in contains.get(database["id"], []):
            table_database[target] = database["id"]

    edges: dict[tuple[str, str], _Edge] = {}
    external_labels: dict[str, str] = {}

    def link(source: str, target: str, kind: str, evidence_ids: list[str], detail: str | None = None) -> None:
        edge = edges.setdefault((source, target), _Edge(source, target))
        edge.kinds.add(kind)
        edge.evidence.update(evidence_ids)
        if detail and detail not in edge.detail:
            edge.detail.append(detail)

    def external(entry: ExternalService, vendor_label: str | None = None) -> str:
        node_key = f"ext:{entry.key}"
        current = external_labels.get(node_key)
        if vendor_label is not None or current is None:
            external_labels[node_key] = vendor_label or current or entry.label
        return node_key

    # Dependencies a service's modules import: the strongest use signal for packages.
    imported: set[tuple[str, str]] = set()
    for relationship in ir["relationships"]:
        if relationship["type"] != "imports":
            continue
        target = nodes.get(relationship["target"])
        owner = member_owner.get(relationship["source"])
        if target is None or target["type"] != "dependency" or owner is None:
            continue
        for entry in CATALOG:
            if _matches_dependency(entry, target["name"]):
                link(owner, external(entry), "imported", relationship["evidence_ids"], target["name"])
                imported.add((owner, entry.key))

    # Declared dependencies, attributed per manifest line: one dependency may be declared by several applications.
    declarations: dict[str, list[str]] = {}
    for relationship in ir["relationships"]:
        if relationship["type"] == "depends_on" and nodes.get(relationship["target"], {}).get("type") == "dependency":
            declarations.setdefault(relationship["target"], []).extend(relationship["evidence_ids"])
    for node in sorted(nodes.values(), key=lambda item: item["id"]):
        if node["type"] != "dependency":
            continue
        entries = [entry for entry in CATALOG if _matches_dependency(entry, node["name"])]
        if not entries:
            continue
        for evidence_id in sorted(set(node.get("evidence_ids", [])) | set(declarations.get(node["id"], []))):
            item = evidence.get(evidence_id)
            if item is None:
                continue
            manifest = item["path"]
            owner = _owner(manifest.rsplit("/", 1)[0] if "/" in manifest else "", item["repository_id"], roots)
            if owner is None:
                continue
            for entry in entries:
                link(owner, external(entry), "declared", [evidence_id], node["name"])

    # Configuration keys, attributed by file location.
    for node in sorted(nodes.values(), key=lambda item: item["id"]):
        if node["type"] != "configuration":
            continue
        repository = next((evidence[i]["repository_id"] for i in node.get("evidence_ids", []) if i in evidence), "")
        owner = _owner(node["name"], repository, roots)
        if owner is None:
            continue
        keys = node["attributes"].get("keys", [])
        for entry in CATALOG:
            hits = sorted(key for key in keys if _tokens(key) & set(entry.config_tokens))
            if not hits:
                continue
            vendor = next((label for token, label in VENDOR_TOKENS.get(entry.key, {}).items() if any(token in _tokens(key) for key in hits)), None)
            link(owner, external(entry, vendor), "configured", node.get("evidence_ids", []), f"{len(hits)} keys in {node['name']}")
        if any(_tokens(key) & DATASOURCE_TOKENS for key in keys):
            for database in databases:
                if database["attributes"].get("repository_id") == repository:
                    link(owner, database["id"], "configured", node.get("evidence_ids", []), f"datasource in {node['name']}")

    # Entity to table mappings, attributed to the service that holds the entity.
    mapped: dict[tuple[str, str], set[str]] = {}
    for relationship in ir["relationships"]:
        if relationship["type"] != "maps_to":
            continue
        owner = member_owner.get(relationship["source"])
        database = table_database.get(relationship["target"])
        if owner is None or database is None:
            continue
        link(owner, database, "mapped", relationship["evidence_ids"])
        mapped.setdefault((owner, database), set()).add(relationship["target"])
    for (owner, database), tables in mapped.items():
        edges[(owner, database)].detail.append(f"{_count(len(tables), 'table')} mapped (inferred)")

    # HTTP calls to endpoints of another application. A literal path is a match of facts; a template path only
    # matches a pattern, so it is drawn dashed. Nothing is resolved at runtime (#121).
    endpoint_owner: dict[str, str] = {}
    for relationship in ir["relationships"]:
        if relationship["type"] == "exposes" and relationship["source"] in member_owner:
            endpoint_owner[relationship["target"]] = member_owner[relationship["source"]]
    endpoints = [(node, endpoint_owner[node["id"]]) for node in sorted(nodes.values(), key=lambda item: item["id"])
                 if node["type"] == "endpoint" and node["id"] in endpoint_owner]
    requests: dict[str, int] = {}
    calls: dict[tuple[str, str], list[int]] = {}
    environment_bases: dict[tuple[str, str], set[str]] = {}
    for relationship in sorted(ir["relationships"], key=lambda item: item["id"]):
        request = nodes.get(relationship["target"], {})
        owner = member_owner.get(relationship["source"])
        if relationship["type"] != "requests" or request.get("type") != "http_request" or owner is None:
            continue
        # Only within one repository: a call into another repository stays an ADR-018 candidate until confirmed.
        repository = nodes[owner]["attributes"].get("repository_id")
        same_repository = [(node, service) for node, service in endpoints if nodes[service]["attributes"].get("repository_id") == repository]
        matched = _called_endpoints(request, same_repository, owner)
        if not matched:
            requests[owner] = requests.get(owner, 0) + 1
            continue
        # A literal path that fits endpoints of two applications does not say which one it calls.
        literal = request["attributes"].get("url_kind") == "literal" and len({target for _, target in matched}) == 1
        for endpoint, target in matched:
            kind = "called" if literal else "called-by-pattern"
            link(owner, target, kind, relationship["evidence_ids"] + endpoint.get("evidence_ids", []))
        for target in {target for _, target in matched}:
            counts = calls.setdefault((owner, target), [0, 0])
            counts[0 if literal else 1] += 1
            if request["attributes"].get("base_url_environment_default"):
                environment_bases.setdefault((owner, target), set()).add(request["attributes"]["base_url"])
    for pair, (literal, pattern) in calls.items():
        edges[pair].detail.append(f"{_count(literal, 'call')} with a literal path, {pattern} by path pattern")
        for base in sorted(environment_bases.get(pair, ())):
            edges[pair].detail.append(f"base URL {base} is the default of an environment variable")

    def ref(evidence_id: str) -> str:
        item = evidence.get(evidence_id)
        if not item:
            return evidence_id
        location = f"{item['repository_id']}:{item['path']}"
        if item.get("kind") == "span":
            location += f":{item['line_start']}-{item['line_end']}"
        return location

    def refs(evidence_ids: set[str] | list[str]) -> str:
        return ", ".join(sorted({ref(i) for i in evidence_ids})) or "none"

    keys = {service["id"]: _key("app", service["id"]) for service in services}
    keys.update({database["id"]: _key("db", database["id"]) for database in databases})
    keys.update({node_key: _key("ext", node_key) for node_key in external_labels})

    facts: dict[str, Any] = {"nodes": [], "edges": []}
    lines = ["flowchart LR", "    %% System view: applications, data stores and external services from extracted facts (deterministic)."]
    # Applications on the left, what they use on the right: data stores and external services get their own groups so
    # every edge runs left to right instead of crossing a shared box.
    by_repository: dict[str, list[str]] = {}
    for service in services:
        by_repository.setdefault(service["attributes"].get("repository_id", ""), []).append(service["id"])
    for repository in sorted(by_repository):
        lines.append(f'    subgraph {_key("repo", repository)}["{_quoted(f"Applications: {repository}" if repository else "Applications")}"]')
        for node_id in by_repository[repository]:
            node = nodes[node_id]
            root = next(root for service_id, _, root in roots if service_id == node_id)
            label = _application_label(node, root, members(node_id), exposes)
            if requests.get(node_id):
                label += f" · {_count(requests[node_id], 'HTTP call site')} not matched to an endpoint"
            lines.append(f'        {keys[node_id]}["{_quoted(label)}"]')
            lines.append(f"        %% evidence {keys[node_id]}: {refs(node.get('evidence_ids', []))}")
            facts["nodes"].append({"id": keys[node_id], "kind": "application", "name": node["name"], "summary": label,
                                   "repository_id": repository, "root": root})
        lines.append("    end")
    if databases:
        lines.append('    subgraph data_stores["Data stores"]')
        for node in databases:
            attributes = node["attributes"]
            engine = {"postgresql": "PostgreSQL"}.get(attributes.get("engine", ""), attributes.get("engine", "database"))
            label = " · ".join([node["name"], engine, _count(int(attributes.get("table_count", 0)), "table")]
                               + ([attributes["migration_tool"]] if attributes.get("migration_tool") else []))
            lines.append(f'        {keys[node["id"]]}[("{_quoted(label)}")]')
            lines.append(f"        %% evidence {keys[node['id']]}: {refs(node.get('evidence_ids', []))}")
            facts["nodes"].append({
                "id": keys[node["id"]], "kind": "data-store", "name": node["name"], "summary": label,
                "repository_id": attributes.get("repository_id", ""),
                "paths": sorted({evidence[i]["path"] for i in node.get("evidence_ids", []) if i in evidence}),
            })
        lines.append("    end")
    if external_labels:
        lines.append('    subgraph external_services["External services"]')
        for node_key in sorted(external_labels):
            lines.append(f'        {keys[node_key]}{{{{"{_quoted(external_labels[node_key])}"}}}}')
            facts["nodes"].append({"id": keys[node_key], "kind": "external-service", "name": external_labels[node_key]})
        lines.append("    end")
    database_ids = {database["id"] for database in databases}
    for (source, target), edge in sorted(edges.items(), key=lambda item: (keys[item[0][0]], keys[item[0][1]])):
        strongest = max(edge.kinds, key=lambda kind: STRENGTH[kind])
        solid = STRENGTH[strongest] >= 3
        if target in database_ids:
            label = "datasource" if "configured" in edge.kinds else "entity mapping (inferred)"
        elif (source, target) in calls:
            literal, pattern = calls[(source, target)]
            label = f"HTTP: {literal} literal" + (f", {pattern} by pattern" if pattern else "") if literal else f"HTTP: {pattern} by path pattern"
        else:
            label = "" if solid else "declared only"
        arrow = "-->" if solid else "-.->"
        lines.append(f"    %% evidence {keys[source]} -> {keys[target]}: {refs(edge.evidence)}")
        lines.append(f"    %% basis {keys[source]} -> {keys[target]}: {_quoted('; '.join(sorted(edge.kinds)) + ('; ' + '; '.join(edge.detail) if edge.detail else ''))}")
        lines.append(f'    {keys[source]} {arrow}|"{_quoted(label)}"| {keys[target]}' if label else f"    {keys[source]} {arrow} {keys[target]}")
        facts["edges"].append({"id": f"{keys[source]}->{keys[target]}", "source": keys[source], "target": keys[target],
                               "basis": "solid" if solid else "dashed", "kinds": sorted(edge.kinds), "label": label})
    lines.append("    %% Solid: imported in code, set in configuration, or an HTTP call with a literal path matching an endpoint."
                 " Dashed: declared dependency, inferred entity mapping, or HTTP calls that match an endpoint only by path pattern.")
    return "\n".join(lines) + "\n", facts
