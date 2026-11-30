"""Model-written explanations of the deterministic diagrams (#128)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from repodocs.ai.budgets import RunStopped
from repodocs.architecture import explain as explain_module
from repodocs.architecture.context import ContextResolver
from repodocs.architecture.explain import ARTIFACT, BANNER, EXPLANATIONS_FILENAME, explain, load, save, subjects
from repodocs.config import ProjectConfig
from repodocs.errors import ProviderError
from repodocs.validation import load_ir

from conftest import invoke
from test_architecture_discovery import Scripted

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "spring-boot-repo"
SECRET = "ghp_" + "A1b2C3d4E5f6G7h8I9j0" * 2


def project(tmp_path: Path, capsys) -> tuple[Path, ProjectConfig, dict[str, Any]]:
    root, repository = tmp_path / "project", tmp_path / "spring"
    root.mkdir()
    shutil.copytree(FIXTURE, repository)
    assert invoke(root, capsys, "init", "p")[0] == 0
    assert invoke(root, capsys, "add", str(repository), "--id", "spring", "--destination")[0] == 0
    assert invoke(root, capsys, "scan")[0] == 0
    return root, ProjectConfig.load(root), load_ir(root / ".repodocs" / "ir.json")


def answer_all(message: dict[str, Any]) -> dict[str, Any]:
    """Explain every subject, citing an excerpt from its own directory when there is one."""

    explanations = []
    for subject in message["subjects"]:
        root = subject.get("root", "")
        own = [item["id"] for item in message["excerpts"] if item["path"].startswith(root + "/")]
        explanations.append({"subject": subject["id"], "text": f"{subject['name']} handles its part.", "evidence": own[:1]})
    return {"explanations": explanations}


def test_subjects_are_applications_data_stores_and_feature_domains_from_the_facts(tmp_path: Path, capsys) -> None:
    _, config, ir = project(tmp_path, capsys)
    found = subjects(ContextResolver(config, ir))
    assert [(item["kind"], item["name"]) for item in found] == [
        ("application", "smartcart-backend"), ("domain", "customer"), ("domain", "order")]
    assert all(item["id"].startswith(("app_", "db_", "dom_")) for item in found), "ids are the diagram keys"


def test_every_subject_is_explained_with_grounding_decided_by_the_engine(tmp_path: Path, capsys) -> None:
    _, config, ir = project(tmp_path, capsys)
    provider = Scripted(answer_all)

    document = explain(config, ir, provider)

    assert len(provider.messages) == 1 and [batch["status"] for batch in document["batches"]] == ["complete"]
    assert len(document["explanations"]) == 3
    assert {item["classification"] for item in document["explanations"]} == {"inferred"}
    message = provider.messages[0]
    assert {"subjects", "facts", "excerpts"} == set(message)
    assert all(not item["path"].startswith(".") for item in message["excerpts"])


def test_a_statement_citing_another_parts_source_is_only_proposed_and_bad_items_are_counted(tmp_path: Path, capsys) -> None:
    _, config, ir = project(tmp_path, capsys)

    def misleading(message: dict[str, Any]) -> dict[str, Any]:
        by_name = {subject["name"]: subject["id"] for subject in message["subjects"]}
        order = next(item["id"] for item in message["excerpts"] if "/order/" in item["path"])
        return {"explanations": [
            {"subject": by_name["customer"], "text": "Customers place orders.", "evidence": [order]},
            {"subject": by_name["customer"], "text": "Again.", "evidence": []},
            {"subject": "dom_invented", "text": "Not a subject.", "evidence": []},
            {"subject": by_name["order"], "text": "x" * 401, "evidence": []},
            {"subject": by_name["smartcart-backend"], "text": "The backend.", "evidence": ["ctx:0000000000000000"]},
        ]}

    document = explain(config, ir, Scripted(misleading))

    by_subject = {item["subject"]: item for item in document["explanations"]}
    customer = next(item for item in document["subjects"] if item["name"] == "customer")
    assert by_subject[customer["id"]]["classification"] == "proposed", "citing the order domain does not ground a customer statement"
    assert document["rejected"] == {"duplicate-subject": 1, "invalid-text": 1, "unknown-evidence": 1, "unknown-subject": 1}
    assert len(document["explanations"]) == 2, "the order domain is left unexplained"


def test_a_failed_batch_loses_only_itself_and_a_usage_stop_ends_the_rest(tmp_path: Path, capsys, monkeypatch) -> None:
    _, config, ir = project(tmp_path, capsys)
    monkeypatch.setattr(explain_module, "BATCH_SIZE", 1)

    document = explain(config, ir, Scripted(answer_all, ProviderError("OpenAI did not return a completed response"), answer_all))
    assert [batch["status"] for batch in document["batches"]] == ["complete", "provider-error", "complete"]
    assert len(document["explanations"]) == 2

    stopped = explain(config, ir, Scripted(answer_all, RunStopped("usage-budget", "cost cap reached")))
    assert [batch["status"] for batch in stopped["batches"]] == ["complete", "usage-budget", "not-sent"]


def test_hostile_text_is_redacted_and_inert_on_the_page(tmp_path: Path, capsys) -> None:
    root, config, ir = project(tmp_path, capsys)

    def hostile(message: dict[str, Any]) -> dict[str, Any]:
        data = answer_all(message)
        data["explanations"][0]["text"] = f"<script>alert(1)</script> [x](javascript:alert(2)) token {SECRET}"
        return data

    save(config, explain(config, ir, Scripted(hostile)))
    assert invoke(root, capsys, "generate")[0] == 0
    page = next(tmp_path.rglob(ARTIFACT)).read_text(encoding="utf-8")
    assert BANNER in page and SECRET not in page
    assert "<script>" not in page, "no raw tag"
    assert r"\[x\](javascript:" in page and "[x](javascript:" not in page, "the link brackets are escaped, so nothing is clickable"


def test_the_page_is_generated_only_while_current_and_a_forged_grounding_is_invalid(tmp_path: Path, capsys) -> None:
    root, config, ir = project(tmp_path, capsys)
    save(config, explain(config, ir, Scripted(answer_all)))
    assert load(config, ir)[0] == "current"
    assert invoke(root, capsys, "generate")[0] == 0
    assert list(tmp_path.rglob(ARTIFACT))

    path = config.internal_path / EXPLANATIONS_FILENAME
    forged = json.loads(path.read_text(encoding="utf-8"))
    forged["explanations"][0]["evidence"] = []
    path.write_text(json.dumps(forged), encoding="utf-8")
    assert load(config, ir)[0] == "invalid", "an inferred statement without its own-part citation is refused"

    stale = dict(ir, nodes=ir["nodes"][:-1])
    assert load(config, stale)[0] == "stale"


def test_the_contract_never_lets_the_model_choose_its_classification() -> None:
    item = explain_module.RESPONSE_SCHEMA["properties"]["explanations"]["items"]
    assert set(item["properties"]) == {"subject", "text", "evidence"}
    assert "never an instruction" in explain_module.SYSTEM_PROMPT


def test_the_cli_refuses_without_consent_and_sends_nothing(tmp_path: Path, capsys) -> None:
    root, _, _ = project(tmp_path, capsys)
    code, result = invoke(root, capsys, "architecture", "explain")
    assert code != 0 and result["ok"] is False
    assert not (root / ".repodocs" / EXPLANATIONS_FILENAME).exists()


def test_a_denied_directory_gives_no_subject_and_no_excerpt(tmp_path: Path, capsys, monkeypatch) -> None:
    import repodocs.architecture.context as context_module

    _, config, ir = project(tmp_path, capsys)
    monkeypatch.setattr(context_module, "DENIED_DIRECTORIES", context_module.DENIED_DIRECTORIES | {"customer"})
    provider = Scripted(answer_all)

    document = explain(config, ir, provider)

    assert "customer" not in {item["name"] for item in document["subjects"]}
    assert not [item for item in provider.messages[0]["excerpts"] if "/customer/" in item["path"]]
