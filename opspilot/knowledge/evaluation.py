import hashlib
import json
from pathlib import Path

from opspilot.knowledge.embeddings import tokens

STOPWORDS = set("the a an and or of for to in is are we should how what who with before after does do about needs need it our have can".split())


def unsupported_baseline(query, evidence):
    """Explicit lexical abstention baseline only; not calibrated semantic answerability."""
    query_terms = set(tokens(query)) - STOPWORDS
    overlap = set()
    for item in evidence:
        overlap |= query_terms & set(tokens(item.title + " " + item.section + " " + item.text))
    return len(overlap) < 2


def evaluate(index, dataset):
    raw = Path(dataset).read_bytes()
    examples = json.loads(raw)
    answerable = [row for row in examples if row["expected"]]
    unsupported = [row for row in examples if not row["expected"]]
    report = {"embedding_provider": index.embeddings.identity,
              "semantic_quality_verified": not index.embeddings.identity.startswith("deterministic:"),
              "dataset_sha256": hashlib.sha256(raw).hexdigest(), "index": index.status(),
              "answerable_queries": len(answerable), "unsupported_queries": len(unsupported),
              "unsupported_assessment": "Two-content-token lexical abstention baseline; not Knowledge Agent or live semantic validation",
              "modes": {}}
    for mode in ("semantic", "keyword", "hybrid"):
        recall, reciprocal, details = [], [], []
        abstained, raw_nonempty = 0, 0
        for row in examples:
            evidence = index.retrieve(row["query"], mode=mode, top_k=5)
            keys = [f"{e.document_id}/{e.section_id}" for e in evidence]
            expected = set(row["expected"])
            record = {"id": row["id"], "results": keys}
            if expected:
                score = len(set(keys) & expected) / len(expected)
                rank = next((i for i, key in enumerate(keys, 1) if key in expected), None)
                rr = 1/rank if rank else 0.0
                recall.append(score)
                reciprocal.append(rr)
                record.update(recall_at_5=score, reciprocal_rank_at_5=rr)
            else:
                abstain = unsupported_baseline(row["query"], evidence)
                record.update(baseline_abstained=abstain, raw_hits=len(evidence))
                abstained += int(abstain)
                raw_nonempty += int(bool(evidence))
            details.append(record)
        report["modes"][mode] = {"recall_at_5": round(sum(recall)/len(recall), 6),
            "mrr_at_5": round(sum(reciprocal)/len(reciprocal), 6),
            "unsupported_baseline_abstained": abstained, "unsupported_raw_nonempty": raw_nonempty,
            "details": details}
    return report
