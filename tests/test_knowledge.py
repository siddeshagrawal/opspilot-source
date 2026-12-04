import json
from pathlib import Path
import shutil

import pytest

from opspilot.config import Settings
from opspilot.knowledge.embeddings import DeterministicEmbeddings
from opspilot.knowledge.evaluation import evaluate
from opspilot.knowledge.grounding import validate_plan
from opspilot.knowledge.index import IndexNotReady, KnowledgeIndex, reciprocal_rank_fusion
from opspilot.knowledge.ingestion import bounded_paragraphs, parse_document
from opspilot.schemas import ApprovalDecision, EvidenceAssessment, IncidentRequest
from opspilot.services.llm import DeterministicAgents
from opspilot.workflow.graph import ConflictError, WorkflowService

CORPUS = Path("knowledge_base/corpus")


class CountingEmbeddings(DeterministicEmbeddings):
    def __init__(self):
        self.documents = 0
        self.fail = False

    def embed_documents(self, texts):
        if self.fail:
            raise RuntimeError("Synthetic embedding provider failure")
        self.documents += len(texts)
        return super().embed_documents(texts)


@pytest.fixture
def index(tmp_path):
    instance = KnowledgeIndex(tmp_path / "index", CountingEmbeddings())
    instance.ingest(CORPUS)
    yield instance
    instance.close()


@pytest.fixture
def incident():
    return IncidentRequest(title="API unavailable", description="The demo API returns HTTP 503 errors after deployment.", service="demo-api")


def test_parse_metadata_and_bounded_chunks():
    chunks = parse_document(CORPUS / "07-changes.md", CORPUS)
    assert chunks[0]["document_id"] == "POL-CHANGE"
    assert chunks[0]["document_type"] == "policy"
    assert chunks[0]["version"] == "2.0"
    assert chunks[0]["effective_date"] == "2026-11-15"
    assert chunks[0]["source_path"] == "07-changes.md"
    assert chunks[0]["section_id"] == "authorization"
    assert "CHG-001" in chunks[0]["text"]
    assert chunks == parse_document(CORPUS / "07-changes.md", CORPUS)
    long = bounded_paragraphs(" ".join(["policy-clause"] * 500))
    assert len(long) > 1 and all(len(part) <= 1600 for part in long)
    paragraphs = ["First binding clause.", "Second binding clause.", "Third binding clause."]
    result = bounded_paragraphs("\n\n".join(paragraphs), limit=50, overlap=24)
    assert all(any(clause in part for part in result) for clause in paragraphs)


def test_plain_text_and_incomplete_metadata(tmp_path):
    file = tmp_path / "policy.txt"
    file.write_text((CORPUS / "07-changes.md").read_text(), encoding="utf-8")
    assert parse_document(file, tmp_path)[0]["source_path"] == "policy.txt"
    file.write_text("No metadata", encoding="utf-8")
    with pytest.raises(ValueError, match="Metadata"):
        parse_document(file, tmp_path)


def test_idempotent_changed_and_removed_documents(tmp_path):
    corpus = tmp_path / "corpus"
    shutil.copytree(CORPUS, corpus)
    provider = CountingEmbeddings()
    instance = KnowledgeIndex(tmp_path / "index", provider)
    try:
        first = instance.ingest(corpus)
        assert first["documents"] == 12
        assert first["chunks"] == 24
        assert provider.documents == 24
        assert instance.ingest(corpus)["embedded_chunks"] == 0
        changed = corpus / "05-database.md"
        changed.write_text(changed.read_text().replace("version: 1.2", "version: 1.3").replace("SQLSTATE 53300,", "SQLSTATE 53300, updated guidance,"), encoding="utf-8")
        update = instance.ingest(corpus)
        assert update["embedded_chunks"] == 2
        assert update["removed_chunks"] == 2
        assert provider.documents == 26
        assert all(hit.version == "1.3" for hit in instance.retrieve("connections", filters={"document_id": "RUN-DB"}))
        changed.unlink()
        removed = instance.ingest(corpus)
        assert removed["documents"] == 11 and removed["removed_chunks"] == 2
        assert not instance.retrieve("connections", filters={"document_id": "RUN-DB"})
    finally:
        instance.close()


def test_persistent_retrieval_reconstruction(tmp_path):
    first = KnowledgeIndex(tmp_path, DeterministicEmbeddings())
    first.ingest(CORPUS)
    ids = [hit.evidence_id for hit in first.retrieve("SQLSTATE 53300", mode="hybrid")]
    first.close()
    second = KnowledgeIndex(tmp_path, DeterministicEmbeddings())
    try:
        assert [hit.evidence_id for hit in second.retrieve("SQLSTATE 53300", mode="hybrid")] == ids
    finally:
        second.close()


def test_rrf_dedup_and_ranking():
    ids, scores = reciprocal_rank_fusion([["a", "b", "a"], ["b", "c"]])
    assert ids == ["b", "a", "c"]
    assert scores["a"] == 1/61
    assert scores["b"] == 1/62 + 1/61


@pytest.mark.parametrize("query", ["TKT-001 mandatory fields", 'TKT-001 \" OR ( NEAR:*', "SQLSTATE 53300"])
def test_keyword_identifier_and_safe_fts(index, query):
    hits = index.retrieve(query, mode="keyword")
    assert hits
    expected = "RUN-DB" if "53300" in query else "POL-TICKET"
    assert expected in {hit.document_id for hit in hits}
    assert len({hit.evidence_id for hit in hits}) == len(hits)
    assert all(hit.text and hit.section and hit.source_path for hit in hits)


def test_empty_query_filters_and_context_bounds(index):
    assert not index.retrieve("!!!")
    assert not index.retrieve("")
    hits = index.retrieve("rollback policy", filters={"document_type": "policy"}, top_k=100, context_chars=2000)
    assert len(hits) <= 12 and sum(len(hit.text) for hit in hits) <= 2000
    assert all(hit.document_type == "policy" for hit in hits)
    with pytest.raises(ValueError):
        index.retrieve("rollback", filters={"$where": "bad"})


def test_incomplete_ingestion_and_recovery(index):
    index.embeddings.fail = True
    with pytest.raises(RuntimeError):
        index.ingest(CORPUS, rebuild=True)
    assert not index.status()["ready"]
    with pytest.raises(IndexNotReady):
        index.retrieve("ticket")
    index.embeddings.fail = False
    assert index.ingest(CORPUS)["ready"]


def test_inconsistent_fts_and_vector_detection(index):
    with index.db:
        index.db.execute("DELETE FROM search WHERE rowid=(SELECT min(rowid) FROM search)")
    assert not index.status()["ready"]
    # Repair FTS without needlessly reembedding unchanged vector records.
    assert index.ingest(CORPUS)["embedded_chunks"] == 0
    first_id = index.collection.get(limit=1)["ids"][0]
    index.collection.delete(ids=[first_id])
    assert not index.status()["ready"]
    assert index.ingest(CORPUS)["embedded_chunks"] == 1


def test_embedding_namespace_isolation(index, tmp_path):
    other = CountingEmbeddings()
    other.identity = "deterministic:other-model:256"
    second = KnowledgeIndex(tmp_path / "index", other)
    try:
        assert second.path != index.path
        assert not second.status()["ready"]
    finally:
        second.close()


class RetryAgents(DeterministicAgents):
    def __init__(self, always=False):
        self.assessments = 0
        self.queries = []
        self.always = always

    def call(self, role, context):
        if role == "knowledge_query":
            self.queries.append(context)
        value, usage = super().call(role, context)
        if role == "knowledge_assess":
            self.assessments += 1
            if self.always or self.assessments == 1:
                value.sufficient = False
                value.missing_information = ["Need current ticket authorization evidence"]
        return value, usage


def test_bounded_retry_reformulates_and_reaches_interrupt(tmp_path, index, incident):
    agents = RetryAgents()
    service = WorkflowService(tmp_path / "flows", agents, knowledge=index)
    try:
        view = service.start(incident)
        assert view.status == "awaiting_approval"
        assert agents.assessments == 2
        assert "assessment" in agents.queries[1]
        assert len(view.state["retrieval_history"]) == 2
        assert view.state["retrieval_history"][0]["queries"] != view.state["retrieval_history"][1]["queries"]
        assert any(event.node == "retrieval" and event.metadata.get("chunk_ids") for event in view.events)
    finally:
        # The fixture owns this index; keep ownership explicit here.
        service.connection.close()
        service.store.close()


def test_insufficient_evidence_blocks_after_one_retry(tmp_path, index, incident):
    agents = RetryAgents(always=True)
    service = WorkflowService(tmp_path / "flows", agents, knowledge=index)
    try:
        view = service.start(incident)
        assert view.status == "blocked"
        assert agents.assessments == 2
        assert not service.store.executions(view.workflow_id)
        assert "plan" not in view.state
    finally:
        service.connection.close()
        service.store.close()


def test_citation_provenance_and_payload_guard(tmp_path, index, incident):
    service = WorkflowService(tmp_path / "flows", DeterministicAgents(), knowledge=index)
    try:
        view = service.start(incident)
        assert view.status == "awaiting_approval"
        assert view.state["plan"]["grounded_steps"]
        from opspilot.schemas import ExecutionPlan
        plan = ExecutionPlan.model_validate(view.state["plan"])
        plan.evidence[0].excerpt += " fabricated clause"
        with pytest.raises(ValueError, match="provenance"):
            validate_plan(view.state, plan)
        plan = ExecutionPlan.model_validate(view.state["plan"])
        plan.action.evidence_ids = ["fabricated-chunk-id"]
        with pytest.raises(ValueError, match="citation"):
            validate_plan(view.state, plan)
    finally:
        service.connection.close()
        service.store.close()


class BadAssessmentAgents(DeterministicAgents):
    def call(self, role, context):
        if role == "knowledge_assess":
            return EvidenceAssessment(sufficient=True, relevant_ids=["fabricated-id"], missing_information=[], conflicts=[], explanation="fake"), None
        return super().call(role, context)


def test_malformed_assessment_citation_rejected(tmp_path, index, incident):
    service = WorkflowService(tmp_path / "flows", BadAssessmentAgents(), knowledge=index)
    try:
        view = service.start(incident)
        assert view.status == "failed"
        assert not service.store.executions(view.workflow_id)
    finally:
        service.connection.close()
        service.store.close()


def test_security_policy_blocks_general_queue(tmp_path, index):
    service = WorkflowService(tmp_path / "flows", DeterministicAgents(), knowledge=index)
    try:
        view = service.start(IncidentRequest(title="Security incident", description="Suspected credential compromise in Aurora API.", service="Aurora API"))
        assert view.status == "blocked"
        assert not service.store.executions(view.workflow_id)
    finally:
        service.connection.close()
        service.store.close()


def test_unsupported_incident_cannot_execute(tmp_path, index):
    service = WorkflowService(tmp_path / "flows", DeterministicAgents(), knowledge=index)
    try:
        view = service.start(IncidentRequest(title="Quantum calibration", description="Quantum entanglement cryogenic photonics calibration.", service="lab"))
        assert view.status == "blocked"
        assert not service.store.executions(view.workflow_id)
    finally:
        service.connection.close()
        service.store.close()


def test_index_change_requires_fresh_workflow(tmp_path, index, incident):
    service = WorkflowService(tmp_path / "flows", DeterministicAgents(), knowledge=index)
    try:
        view = service.start(incident)
        with index.db:
            index.db.execute("UPDATE manifest SET value='changed' WHERE key='fingerprint'")
        with pytest.raises(ConflictError):
            service.decide(view.workflow_id, ApprovalDecision(decision="approved", action_hash=view.pending_action_hash))
        assert not service.store.executions(view.workflow_id)
    finally:
        service.connection.close()
        service.store.close()


def test_legacy_checkpoint_is_inspectable_but_not_resumable(tmp_path, index, incident):
    service = WorkflowService(tmp_path / "flows", DeterministicAgents(), knowledge=index)
    try:
        view = service.start(incident)
        service.graph.update_state(service.config(view.workflow_id), {"schema_version": 1})
        assert service.get(view.workflow_id).state["schema_version"] == 1
        with pytest.raises(ConflictError, match="Legacy"):
            service.decide(view.workflow_id, ApprovalDecision(decision="approved", action_hash=view.pending_action_hash))
    finally:
        service.connection.close()
        service.store.close()


def test_evaluation_metrics_reproducible(index):
    first = evaluate(index, "evals/retrieval.json")
    second = evaluate(index, "evals/retrieval.json")
    assert first == second
    assert first["answerable_queries"] == 12 and first["unsupported_queries"] == 3
    assert not first["semantic_quality_verified"]
    for result in first["modes"].values():
        assert 0 <= result["recall_at_5"] <= 1
        assert 0 <= result["mrr_at_5"] <= 1


class MissingFieldsAgents(DeterministicAgents):
    def __init__(self, always=False):
        self.plans = 0
        self.always = always

    def call(self, role, context):
        value, usage = super().call(role, context)
        if role == "planner":
            self.plans += 1
            if self.always or self.plans == 1:
                value.action.owner = ""
        return value, usage


@pytest.mark.parametrize("always,expected", [(False, "awaiting_approval"), (True, "blocked")])
def test_mandatory_policy_guard_overrides_acceptable_llm_review(tmp_path, index, incident, always, expected):
    service = WorkflowService(tmp_path / "flows", MissingFieldsAgents(always), knowledge=index)
    try:
        view = service.start(incident)
        assert view.status == expected
        assert "TKT-001" in str(view.state["revision_history"][0]["review"]["mandatory_violations"])
        assert view.state["revision_history"][0]["review"]["verdict"] == "revise"
        assert not service.store.executions(view.workflow_id)
    finally:
        service.connection.close()
        service.store.close()


class FalseSufficiencyAgents(DeterministicAgents):
    def call(self, role, context):
        if role == "knowledge_assess":
            return EvidenceAssessment(sufficient=True, relevant_ids=[], missing_information=[], conflicts=[], explanation="unsupported claim"), None
        return super().call(role, context)


def test_llm_cannot_bypass_required_policy_evidence(tmp_path, index, incident):
    service = WorkflowService(tmp_path / "flows", FalseSufficiencyAgents(), knowledge=index)
    try:
        view = service.start(incident)
        assert view.status == "blocked"
        assert len(view.state["retrieval_history"]) == 2
        assert not service.store.executions(view.workflow_id)
    finally:
        service.connection.close()
        service.store.close()


def test_database_identifier_drives_grounded_owner_and_runbook(tmp_path, index):
    service = WorkflowService(tmp_path / "flows", DeterministicAgents(), knowledge=index)
    try:
        view = service.start(IncidentRequest(title="Ledger SQLSTATE 53300", description="Ledger reports SQLSTATE 53300 and acquisition timeouts.", service="Ledger"))
        assert view.status == "awaiting_approval"
        assert view.state["plan"]["action"]["owner"] == "Database On-call"
        cited = {key for step in view.state["plan"]["grounded_steps"] for key in step["evidence_ids"]}
        assert any(key.startswith("RUN-DB:") for key in cited)
    finally:
        service.connection.close()
        service.store.close()
