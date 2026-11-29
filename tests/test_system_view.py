"""The fact-based system view (#118): applications, data stores and external services from System IR facts only."""

from __future__ import annotations

import os
import re
from typing import Any

from repodocs.system_view import render_system_view


def _evidence(identity: str, path: str, line: int | None = None) -> dict[str, Any]:
    item = {"id": f"evidence:{identity}", "repository_id": "shop", "path": path, "revision": "a" * 40, "revision_kind": "commit",
            "content_hash": "b" * 64, "analyzer": "test", "kind": "span" if line else "file"}
    if line:
        item.update({"line_start": line, "line_end": line})
    return item


def _node(identity: str, kind: str, name: str, attributes: dict[str, Any], evidence: list[str]) -> dict[str, Any]:
    return {"id": f"node:{identity}", "type": kind, "name": name, "attributes": attributes, "evidence_ids": [f"evidence:{e}" for e in evidence]}


def _rel(identity: str, kind: str, source: str, target: str, evidence: list[str], classification: str = "observed") -> dict[str, Any]:
    return {"id": f"relationship:{identity}", "type": kind, "source": f"node:{source}", "target": f"node:{target}",
            "classification": classification, "confidence": 1.0, "evidence_ids": [f"evidence:{e}" for e in evidence]}


def _ir() -> dict[str, Any]:
    """An API, a worker, a web app and a database, wired like EventShare."""

    evidence = [
        _evidence("api", "backend/src/main/java/shop/Api.java", 5),
        _evidence("worker", "worker/src/main/java/shop/Worker.java", 5),
        _evidence("web", "frontend/package.json"),
        _evidence("db", "backend/src/main/resources/db/migration/V1__init.sql", 1),
        _evidence("cfg-api", "backend/src/main/resources/application.yml"),
        _evidence("cfg-worker", "worker/src/main/resources/application.yml"),
        _evidence("dep-s3", "worker/pom.xml", 40),
        _evidence("dep-otel", "backend/pom.xml", 60),
        _evidence("dep-tc", "backend/pom.xml", 70),
        _evidence("dep-clerk", "frontend/package.json"),
        _evidence("imp-clerk", "frontend/src/app/layout.tsx", 1),
        _evidence("map", "backend/src/main/java/shop/Order.java", 3),
        _evidence("req", "frontend/src/lib/api.ts", 9),
    ]
    nodes = [
        _node("api", "service", "ApiApplication", {"framework": "Spring Boot", "repository_id": "shop"}, ["api"]),
        _node("worker", "service", "WorkerApplication", {"framework": "Spring Boot", "repository_id": "shop"}, ["worker"]),
        _node("web", "service", "shop-web", {"framework": "React", "toolchain": ["next"], "package_directory": "frontend", "repository_id": "shop"}, ["web"]),
        _node("db", "database", "shop database", {"engine": "postgresql", "table_count": 2, "migration_tool": "flyway", "repository_id": "shop"}, ["db"]),
        _node("orders", "table", "orders", {}, ["db"]),
        _node("order", "class", "shop.Order", {"stereotype": "entity"}, ["map"]),
        _node("layout", "module", "frontend/src/app/layout.tsx", {}, ["imp-clerk"]),
        _node("apimod", "module", "frontend/src/lib/api.ts", {}, ["req"]),
        _node("call", "http_request", "GET {API_BASE}{path}", {}, ["req"]),
        _node("cfg-api", "configuration", "backend/src/main/resources/application.yml",
              {"keys": ["shop.r2.bucket", "shop.r2.endpoint", "shop.stripe.secret-key", "spring.datasource.url"]}, ["cfg-api"]),
        _node("cfg-worker", "configuration", "worker/src/main/resources/application.yml", {"keys": ["spring.rabbitmq.host"]}, ["cfg-worker"]),
        _node("s3", "dependency", "software.amazon.awssdk:s3", {"source_manifest": "worker/pom.xml"}, ["dep-s3"]),
        _node("otel", "dependency", "io.opentelemetry:opentelemetry-exporter-otlp", {"source_manifest": "backend/pom.xml"}, ["dep-otel"]),
        _node("tc", "dependency", "org.testcontainers:postgresql", {"source_manifest": "backend/pom.xml"}, ["dep-tc"]),
        _node("clerk", "dependency", "@clerk/nextjs", {"source_manifest": "frontend/package.json"}, ["dep-clerk"]),
    ]
    relationships = [
        _rel("c1", "contains", "db", "orders", ["db"]),
        _rel("c2", "contains", "api", "order", ["map"]),
        _rel("c3", "contains", "web", "layout", ["imp-clerk"]),
        _rel("c4", "contains", "web", "apimod", ["req"]),
        _rel("m1", "maps_to", "order", "orders", ["map"], "inferred"),
        _rel("i1", "imports", "layout", "clerk", ["imp-clerk"]),
        _rel("r1", "requests", "apimod", "call", ["req"]),
    ]
    return {"nodes": nodes, "relationships": relationships, "evidence": evidence}


EDGE = r"^\s+(\w+) (-->|-\.->)(?:\|\"[^\"]*\"\|)? (\w+)$"


def _edges(text: str) -> dict[tuple[str, str], str]:
    names = {key: label for key, label in re.findall(r'^\s+(\w+)(?:\[\(?|\{\{)"([^"]+)"', text, re.M)}
    found = {}
    for source, arrow, target in re.findall(EDGE, text, re.M):
        found[(names[source].split(" · ")[0], names[target].split(" · ")[0])] = "solid" if arrow == "-->" else "dashed"
    return found


def test_the_view_shows_applications_data_stores_and_evidenced_external_services() -> None:
    text = render_system_view(_ir())
    assert text is not None
    edges = _edges(text)
    assert edges[("ApiApplication", "shop database")] == "solid", "datasource configuration is observed"
    assert edges[("ApiApplication", "Cloudflare R2 (S3-compatible object storage)")] == "solid", "r2 keys name the vendor"
    assert edges[("ApiApplication", "Stripe (payments)")] == "solid"
    assert edges[("ApiApplication", "OpenTelemetry collector (telemetry)")] == "dashed", "only declared"
    assert edges[("WorkerApplication", "Cloudflare R2 (S3-compatible object storage)")] == "dashed", "declared SDK, no config"
    assert edges[("WorkerApplication", "RabbitMQ")] == "solid"
    assert edges[("shop-web", "Clerk (authentication)")] == "solid", "imported in code"
    assert "1 HTTP call site not matched to an endpoint" in text
    assert "React (Next.js)" in text


def test_test_only_libraries_and_unnamed_vendors_never_appear() -> None:
    ir = _ir()
    text = render_system_view(ir)
    assert "testcontainers" not in text.lower() and "Testcontainers" not in text
    # Without r2 keys the storage is not given a vendor name.
    for node in ir["nodes"]:
        if node["id"] == "node:cfg-api":
            node["attributes"]["keys"] = ["shop.stripe.secret-key"]
    plain = render_system_view(ir)
    assert "Cloudflare" not in plain and "S3-compatible object storage" in plain


def test_every_edge_and_node_cites_evidence_and_output_is_deterministic() -> None:
    first, second = render_system_view(_ir()), render_system_view(_ir())
    assert first == second
    node_keys = re.findall(r'^\s+((?:app|db)_\w+)(?:\[|\[\()"', first, re.M)
    for key in node_keys:
        assert re.search(rf"%% evidence {key}: \S", first)
    for source, _, target in re.findall(EDGE, first, re.M):
        cited = re.search(rf"%% evidence {source} -> {target}: (.+)$", first, re.M)
        assert cited and cited.group(1) != "none"


def test_no_view_without_an_application_or_data_store() -> None:
    assert render_system_view({"nodes": [], "relationships": [], "evidence": []}) is None


def test_hostile_names_are_escaped() -> None:
    ir = _ir()
    ir["nodes"][0]["name"] = 'Api"]; click x "javascript:alert(1)'
    text = render_system_view(ir)
    assert 'javascript:alert(1)"' not in text and '"]; click' not in text


def test_the_real_renderer_draws_the_view() -> None:
    if os.environ.get("REPODOCS_REQUIRE_RENDERER") != "1":
        import pytest

        pytest.skip("set REPODOCS_REQUIRE_RENDERER=1 to check with the pinned Mermaid renderer")
    from repodocs.architecture.render_check import RENDERED, render, svg_problems

    rendered = render({"system.mmd": render_system_view(_ir())})
    assert rendered.status == RENDERED, rendered.message
    assert not svg_problems(rendered.svgs["system.mmd"])


def test_the_view_passes_the_architecture_grammar_check() -> None:
    from repodocs.validation import ValidationError, validate_architecture_flowchart

    validate_architecture_flowchart([line.strip() for line in render_system_view(_ir()).splitlines() if line.strip()])
    # Unlabelled edges are allowed; anything else unknown is still refused.
    validate_architecture_flowchart(["flowchart LR", 'a["A"]', 'b["B"]', "a --> b"])
    import pytest

    with pytest.raises(ValidationError):
        validate_architecture_flowchart(["flowchart LR", 'a["A"]', 'b["B"]', "a --> b; click a call x()"])


def _with_calls(*calls: tuple[str, str, str, str]) -> dict[str, Any]:
    """The fixture plus an API endpoint and helper requests (method, url, url_kind, id) from the web app (#121)."""

    ir = _ir()
    ir["evidence"] += [_evidence("ctl", "backend/src/main/java/shop/OrderController.java", 12)]
    ir["nodes"] += [
        _node("ctl", "class", "shop.OrderController", {"stereotype": "controller"}, ["ctl"]),
        _node("ep", "endpoint", "GET /api/orders/{id}", {"http_method": "GET", "path": "/api/orders/{id}"}, ["ctl"]),
        _node("ep2", "endpoint", "GET /api/orders", {"http_method": "GET", "path": "/api/orders"}, ["ctl"]),
    ]
    ir["relationships"] += [_rel("c5", "contains", "api", "ctl", ["ctl"]), _rel("x1", "exposes", "ctl", "ep", ["ctl"]),
                            _rel("x2", "exposes", "ctl", "ep2", ["ctl"])]
    for method, url, kind, identity in calls:
        ir["nodes"].append(_node(identity, "http_request", f"{method} {url}", {
            "http_method": method, "url": url, "url_kind": kind, "base_url": "/api", "base_url_unresolved": False,
            "base_url_environment_default": True}, ["req"]))
        ir["relationships"].append(_rel(f"r-{identity}", "requests", "apimod", identity, ["req"]))
    return ir


def test_a_helper_call_with_a_literal_path_links_the_web_app_to_the_api_with_evidence() -> None:
    text = render_system_view(_with_calls(("GET", "/orders", "literal", "h1"), ("GET", "/orders/{encodeURIComponent(id)}", "template", "h2")))
    assert _edges(text)[("shop-web", "ApiApplication")] == "solid"
    assert '-->|"HTTP: 1 literal, 1 by pattern"|' in text
    assert "1 call with a literal path, 1 by path pattern; base URL /api is the default of an environment variable" in text
    assert re.search(r"%% evidence app_\w+ -> app_\w+: .*OrderController\.java:12-12.*frontend/src/lib/api\.ts:9-9", text)
    assert "1 HTTP call site not matched" in text, "the unresolved helper fetch itself is still counted"


def test_a_dynamic_path_is_never_drawn_as_observed() -> None:
    text = render_system_view(_with_calls(("GET", "/orders/{id}", "template", "h1")))
    assert _edges(text)[("shop-web", "ApiApplication")] == "dashed"
    assert '-.->|"HTTP: 1 by path pattern"|' in text


def test_unknown_methods_and_unmatched_paths_draw_no_call() -> None:
    text = render_system_view(_with_calls(("ANY", "/orders", "literal", "h1"), ("GET", "/invoices", "literal", "h2"),
                                          ("POST", "/orders", "literal", "h3")))
    assert ("shop-web", "ApiApplication") not in _edges(text)
    assert "4 HTTP call sites not matched to an endpoint" in text


def test_a_call_into_another_repository_is_left_to_confirmed_candidates() -> None:
    ir = _with_calls(("GET", "/orders", "literal", "h1"))
    for node in ir["nodes"]:
        if node["id"] == "node:api":
            node["attributes"]["repository_id"] = "billing"
    text = render_system_view(ir)
    assert ("shop-web", "ApiApplication") not in _edges(text), "a path match across repositories is not drawn (ADR-018)"
    assert "2 HTTP call sites not matched to an endpoint" in text


def test_a_literal_path_served_by_two_applications_is_drawn_only_as_a_pattern() -> None:
    ir = _with_calls(("GET", "/orders", "literal", "h1"))
    ir["evidence"].append(_evidence("wctl", "worker/src/main/java/shop/Status.java", 4))
    ir["nodes"] += [_node("wctl", "class", "shop.Status", {"stereotype": "controller"}, ["wctl"]),
                    _node("wep", "endpoint", "GET /api/orders", {"http_method": "GET", "path": "/api/orders"}, ["wctl"])]
    ir["relationships"] += [_rel("c6", "contains", "worker", "wctl", ["wctl"]), _rel("x3", "exposes", "wctl", "wep", ["wctl"])]
    edges = _edges(render_system_view(ir))
    assert edges[("shop-web", "ApiApplication")] == "dashed" and edges[("shop-web", "WorkerApplication")] == "dashed"
