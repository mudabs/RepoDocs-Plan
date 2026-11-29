"""Backend views per domain (#119): a domain map and one layered detail diagram per domain, from System IR facts."""

from __future__ import annotations

import os
import re
from typing import Any

import pytest

from repodocs.domain_views import MAP_ARTIFACT, detail_name, render_domain_views

BASE = "com.shop.api"


def _evidence(identity: str, path: str, line: int = 1) -> dict[str, Any]:
    return {"id": f"evidence:{identity}", "repository_id": "shop", "path": path, "revision": "a" * 40, "revision_kind": "commit",
            "content_hash": "b" * 64, "analyzer": "test", "kind": "span", "line_start": line, "line_end": line}


def _class(name: str, domain: str, stereotype: str) -> dict[str, Any]:
    package = f"{BASE}.{domain}" if domain else BASE
    return {"id": f"node:{name}", "type": "class", "name": name, "evidence_ids": [f"evidence:{name}"],
            "attributes": {"package": package, "stereotype": stereotype, "repository_id": "shop"}}


def _rel(identity: str, kind: str, source: str, target: str, via: str | None = None, classification: str = "observed") -> dict[str, Any]:
    item = {"id": f"relationship:{identity}", "type": kind, "source": f"node:{source}", "target": f"node:{target}",
            "classification": classification, "confidence": 1.0, "evidence_ids": [f"evidence:{identity}"]}
    if via:
        item["attributes"] = {"via": via}
    return item


def _ir() -> dict[str, Any]:
    classes = [
        _class("OrderController", "orders", "controller"), _class("OrderService", "orders", "service"),
        _class("OrderRepository", "orders", "repository"), _class("Order", "orders", "entity"),
        _class("PaymentService", "payments", "service"), _class("PaymentClient", "payments", "component"),
        _class("AuditService", "audit", "service"),
        _class("AppProperties", "config", "configuration"), _class("Clock", "common", "service"),
    ]
    nodes = [
        {"id": "node:api", "type": "service", "name": "ShopApplication", "evidence_ids": ["evidence:api"],
         "attributes": {"framework": "Spring Boot", "base_package": BASE, "repository_id": "shop"}},
        {"id": "node:orders_table", "type": "table", "name": "orders", "attributes": {}, "evidence_ids": ["evidence:tbl"]},
        {"id": "node:ep1", "type": "endpoint", "name": "GET /orders", "attributes": {}, "evidence_ids": ["evidence:ep1"]},
        {"id": "node:ep2", "type": "endpoint", "name": "POST /orders", "attributes": {}, "evidence_ids": ["evidence:ep2"]},
        *classes,
    ]
    relationships = [
        _rel("x1", "exposes", "OrderController", "ep1"), _rel("x2", "exposes", "OrderController", "ep2"),
        _rel("d1", "depends_on", "OrderController", "OrderService", "constructor"),
        _rel("d2", "depends_on", "OrderService", "OrderRepository", "constructor"),
        _rel("d3", "depends_on", "OrderService", "PaymentService", "constructor"),
        _rel("d4", "depends_on", "OrderService", "PaymentClient", "constructor"),
        _rel("d5", "depends_on", "OrderService", "AuditService", "constructor"),
        _rel("d6", "depends_on", "OrderService", "AppProperties", "constructor"),
        _rel("d7", "depends_on", "PaymentService", "Clock", "constructor"),
        _rel("d8", "depends_on", "OrderRepository", "Order", "repository-entity"),
        _rel("m1", "maps_to", "Order", "orders_table", classification="inferred"),
    ]
    evidence = [_evidence(name, f"src/{name}.java") for name in
                ["api", "tbl", "ep1", "ep2", "x1", "x2", "d1", "d2", "d3", "d4", "d5", "d6", "d7", "d8", "m1"] + [c["name"] for c in classes]]
    return {"nodes": nodes, "relationships": relationships, "evidence": evidence}


def test_the_map_shows_domains_with_counts_and_only_stronger_links_between_feature_domains() -> None:
    views = render_domain_views(_ir())
    text = views[MAP_ARTIFACT]
    assert "orders · 1 controller · 1 service · 1 repository · 2 endpoints · 1 table" in text
    assert "Shared and configuration packages" in text
    drawn = re.findall(r"^\s+(\w+) -->\|\"([^\"]+)\"\| (\w+)$", text, re.M)
    assert drawn == [(drawn[0][0], "2 dependencies", drawn[0][2])], "orders->payments (2) is drawn; orders->audit (1) is not"
    # Every dependency between domains is still cited, including weak and shared ones.
    assert text.count("%% evidence dom_") >= 5


def test_a_domain_detail_has_layers_tables_and_other_domains_as_stubs() -> None:
    text = render_domain_views(_ir())[detail_name("ShopApplication", "orders")]
    for layer in ("Controllers", "Services", "Repositories", "Tables"):
        assert f'["{layer}"]' in text
    assert "OrderController · 2 endpoints" in text
    assert re.search(r'-\.->\|"entity table \(inferred\)"\| tbl_\w+', text), "table mapping is inferred, so dashed"
    assert 'payments: PaymentClient, PaymentService' in text and "audit: AuditService" in text
    assert "AppProperties" not in text.split("%% Also uses shared packages")[0], "shared packages are not drawn"
    assert "%% Also uses shared packages, not drawn: config: AppProperties" in text


def test_every_drawn_edge_cites_evidence_and_output_is_deterministic() -> None:
    first, second = render_domain_views(_ir()), render_domain_views(_ir())
    assert first == second
    for text in first.values():
        for source, target in re.findall(r"^\s+(\w+) -(?:->|\.->)(?:\|\"[^\"]*\"\|)? (\w+)$", text, re.M):
            assert re.search(rf"%% evidence {source} -> {target}: \S", text)


def test_no_views_without_a_spring_boot_service() -> None:
    ir = _ir()
    ir["nodes"] = [node for node in ir["nodes"] if node["type"] != "service"]
    assert render_domain_views(ir) == {}


def test_the_real_renderer_draws_every_view() -> None:
    if os.environ.get("REPODOCS_REQUIRE_RENDERER") != "1":
        pytest.skip("set REPODOCS_REQUIRE_RENDERER=1 to check with the pinned Mermaid renderer")
    from repodocs.architecture.render_check import RENDERED, render, svg_problems

    views = render_domain_views(_ir())
    rendered = render(views)
    assert rendered.status == RENDERED, rendered.message
    assert set(rendered.svgs) == set(views)
    assert all(not svg_problems(svg) for svg in rendered.svgs.values())
