"""The model builds on the fact graph (#122): a connection may cite a system-view fact edge, and the engine checks it."""

from __future__ import annotations

import copy
from typing import Any

from repodocs.architecture.discovery import RESPONSE_SCHEMA, SUPPORT_REASONS, SYSTEM_PROMPT, validate_proposal

FILES = ["api/src/main/java/shop/OrderController.java", "api/src/main/resources/db/migration/V1__init.sql",
         "web/src/lib/api.ts", "web/src/app/page.tsx"]


def _context() -> dict[str, Any]:
    documents = [{"id": f"ctx:{index:016d}", "repository_id": "shop", "path": path, "kind": "source", "line_start": 1, "line_end": 5,
                  "text": "// excerpt", "truncated": False} for index, path in enumerate(FILES)]
    facts = {
        "note": "", "truncated": False,
        "nodes": [
            {"id": "app_api", "kind": "application", "name": "shop-api", "repository_id": "shop", "root": "api"},
            {"id": "app_web", "kind": "application", "name": "shop-web", "repository_id": "shop", "root": "web"},
            {"id": "db_shop", "kind": "data-store", "name": "shop database", "repository_id": "shop",
             "paths": ["api/src/main/resources/db/migration/V1__init.sql"]},
            {"id": "ext_stripe", "kind": "external-service", "name": "Stripe (payments)"},
        ],
        "edges": [
            {"id": "app_web->app_api", "source": "app_web", "target": "app_api", "basis": "solid", "kinds": ["called"], "label": "HTTP: 3 literal"},
            {"id": "app_api->db_shop", "source": "app_api", "target": "db_shop", "basis": "dashed", "kinds": ["mapped"], "label": "entity mapping (inferred)"},
            {"id": "app_api->ext_stripe", "source": "app_api", "target": "ext_stripe", "basis": "solid", "kinds": ["configured"], "label": ""},
        ],
    }
    return {"documents": documents, "facts": facts}


def _ir() -> dict[str, Any]:
    return {"snapshots": [{"repository_id": "shop", "files": [{"path": path} for path in FILES]}], "nodes": [], "evidence": [], "relationships": []}


def _component(name: str, kind: str, members: list[str]) -> dict[str, Any]:
    ids = [f"ctx:{FILES.index(path):016d}" for path in members]
    return {"name": name, "kind": kind, "responsibility": "Does things.", "repository_id": "shop", "members": members,
            "evidence": ids, "confidence": "high"}


def _answer(source: str, target: str, fact: str, label: str = "loads orders") -> dict[str, Any]:
    components = [
        _component("Web app", "frontend", ["web/src/lib/api.ts", "web/src/app/page.tsx"]),
        _component("Orders API", "backend-service", ["api/src/main/java/shop/OrderController.java"]),
        _component("Order store", "database", ["api/src/main/resources/db/migration/V1__init.sql"]),
    ]
    evidence = [item["evidence"][0] for item in components if item["name"] in (source, target)]
    connection = {"source": source, "target": target, "source_repository": "", "target_repository": "", "kind": "calls",
                  "label": label, "evidence": evidence, "confidence": "high", "candidate_id": "", "fact": fact}
    return {"components": components, "connections": [connection], "alternatives": [], "requests": [], "complete": True}


def _connection(raw: dict[str, Any], context: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, int]]:
    validation = validate_proposal(raw, context or _context(), _ir())
    return next(iter(validation.connections.values())), validation.rejected


def test_a_cited_solid_fact_edge_in_the_right_direction_supports_the_connection() -> None:
    connection, _ = _connection(_answer("Web app", "Orders API", "app_web->app_api"))
    assert (connection["support"], connection["support_reasons"], connection["fact"]) == ("supported", ["fact-edge"], "app_web->app_api")


def test_citing_grants_nothing_in_the_wrong_direction_or_for_other_files() -> None:
    reversed_, _ = _connection(_answer("Orders API", "Web app", "app_web->app_api"))
    assert reversed_["support"] != "supported" and "fact-edge-mismatch" in reversed_["support_reasons"]
    raw = _answer("Web app", "Orders API", "app_web->app_api")
    raw["components"][0]["members"].append("api/src/main/java/shop/OrderController.java")  # spans both applications
    spanning, _ = _connection(raw)
    assert spanning["support"] != "supported" and "fact-edge-mismatch" in spanning["support_reasons"]


def test_a_dashed_fact_edge_leaves_the_connection_unverified_and_says_why() -> None:
    connection, _ = _connection(_answer("Orders API", "Order store", "app_api->db_shop", label="reads orders"))
    assert connection["support"] == "unverified" and "fact-edge-dashed" in connection["support_reasons"]


def test_an_unknown_fact_is_counted_and_dropped() -> None:
    connection, rejected = _connection(_answer("Web app", "Orders API", "app_web->nowhere"))
    assert "fact" not in connection and rejected.get("unknown-fact") == 1 and connection["support"] != "supported"


def test_a_fact_edge_never_hides_a_label_the_source_contradicts() -> None:
    connection, _ = _connection(_answer("Web app", "Orders API", "app_web->app_api", label="GET /api/made-up"))
    assert connection["support"] == "unsupported"


def test_without_facts_in_the_context_nothing_changes() -> None:
    context = _context()
    context["facts"] = {"note": "", "nodes": [], "edges": [], "truncated": False}
    connection, rejected = _connection(_answer("Web app", "Orders API", "app_web->app_api"), context)
    assert connection["support"] != "supported" and rejected.get("unknown-fact") == 1


def test_the_contract_tells_the_model_about_facts_and_every_reason_is_explained() -> None:
    connection_schema = RESPONSE_SCHEMA["properties"]["connections"]["items"]
    assert "fact" in connection_schema["required"] and connection_schema["properties"]["fact"] == {"type": "string"}
    assert "`facts`" in SYSTEM_PROMPT and "`fact`" in SYSTEM_PROMPT
    assert {"fact-edge", "fact-edge-dashed", "fact-edge-mismatch"} <= set(SUPPORT_REASONS)


def test_a_stored_view_reproduces_fact_support_and_a_forged_fact_is_invalid() -> None:
    from repodocs.architecture.discovery import _raw_from_view

    validation = validate_proposal(_answer("Web app", "Orders API", "app_web->app_api"), _context(), _ir())
    view = {"components": list(validation.components.values()), "connections": list(validation.connections.values()), "alternatives": []}
    again = validate_proposal(_raw_from_view(view), _context(), _ir())
    assert list(again.connections.values()) == view["connections"]

    forged = copy.deepcopy(view)
    forged["connections"][0]["fact"] = "app_api->ext_stripe"
    redone = validate_proposal(_raw_from_view(forged), _context(), _ir())
    assert list(redone.connections.values())[0]["support"] != "supported"


DOMAIN_FILES = ["api/src/main/java/shop/orders/OrderService.java", "api/src/main/java/shop/payments/PaymentService.java"]


def _domain_context() -> tuple[dict[str, Any], dict[str, Any]]:
    """Two backend domains of the API with an observed dependency between them (#128)."""

    context, ir = _context(), _ir()
    start = len(FILES)
    context["documents"] += [{"id": f"ctx:{start + index:016d}", "repository_id": "shop", "path": path, "kind": "source",
                              "line_start": 1, "line_end": 5, "text": "// excerpt", "truncated": False} for index, path in enumerate(DOMAIN_FILES)]
    ir["snapshots"][0]["files"] += [{"path": path} for path in DOMAIN_FILES]
    context["facts"]["nodes"] += [
        {"id": "dom_orders", "kind": "domain", "name": "orders", "repository_id": "shop", "application": "app_api",
         "root": "api/src/main/java/shop/orders", "shared": False},
        {"id": "dom_payments", "kind": "domain", "name": "payments", "repository_id": "shop", "application": "app_api",
         "root": "api/src/main/java/shop/payments", "shared": False},
    ]
    context["facts"]["edges"].append({"id": "dom_orders->dom_payments", "source": "dom_orders", "target": "dom_payments",
                                      "basis": "solid", "kinds": ["depends-on"], "label": "2 dependencies"})
    return context, ir


def _domain_answer(order_members: list[str], fact: str = "dom_orders->dom_payments") -> dict[str, Any]:
    ids = {path: f"ctx:{(FILES + DOMAIN_FILES).index(path):016d}" for path in FILES + DOMAIN_FILES}
    components = [
        {"name": "Orders", "kind": "backend-service", "responsibility": "Takes orders.", "repository_id": "shop", "members": order_members,
         "evidence": [ids[order_members[0]]], "confidence": "high"},
        {"name": "Payments", "kind": "backend-service", "responsibility": "Charges.", "repository_id": "shop", "members": [DOMAIN_FILES[1]],
         "evidence": [ids[DOMAIN_FILES[1]]], "confidence": "high"},
    ]
    connection = {"source": "Orders", "target": "Payments", "source_repository": "", "target_repository": "", "kind": "depends-on",
                  "label": "uses payments", "evidence": [ids[order_members[0]], ids[DOMAIN_FILES[1]]], "confidence": "high",
                  "candidate_id": "", "fact": fact}
    return {"components": components, "connections": [connection], "alternatives": [], "requests": [], "complete": True}


def test_a_cited_domain_dependency_supports_a_connection_between_those_domains() -> None:
    context, ir = _domain_context()
    validation = validate_proposal(_domain_answer([DOMAIN_FILES[0]]), context, ir)
    connection = next(iter(validation.connections.values()))
    assert (connection["support"], connection["support_reasons"]) == ("supported", ["fact-edge"])


def test_a_domain_citation_grants_nothing_for_files_outside_the_domain_or_reversed() -> None:
    context, ir = _domain_context()
    outside = next(iter(validate_proposal(_domain_answer([DOMAIN_FILES[0], FILES[0]]), context, ir).connections.values()))
    assert outside["support"] != "supported" and "fact-edge-mismatch" in outside["support_reasons"]
    raw = _domain_answer([DOMAIN_FILES[0]])
    raw["connections"][0].update(source="Payments", target="Orders")
    reversed_ = next(iter(validate_proposal(raw, context, ir).connections.values()))
    assert reversed_["support"] != "supported" and "fact-edge-mismatch" in reversed_["support_reasons"]


def test_the_prompt_asks_for_one_component_per_feature_domain() -> None:
    assert "backend domains" in SYSTEM_PROMPT and "feature domain" in SYSTEM_PROMPT
    assert "Prefer a few" not in SYSTEM_PROMPT and "Fewer, supported" not in SYSTEM_PROMPT
