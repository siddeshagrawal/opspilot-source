import argparse
import json
import secrets

from opspilot.config import Settings
from opspilot.knowledge.embeddings import provider_for
from opspilot.knowledge.index import KnowledgeIndex


def main():
    parser = argparse.ArgumentParser(description="OpsPilot operational knowledge index")
    parser.add_argument("command", choices=["ingest", "status", "evaluate"])
    parser.add_argument("--mode", choices=["live", "deterministic"], default=None)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--corpus")
    parser.add_argument("--dataset", default="evals/retrieval.json")
    args = parser.parse_args()
    # CLI never serves authenticated HTTP. Use an ephemeral value compatible with hosted validation.
    overrides = {"app_auth_token": secrets.token_urlsafe(32)}
    if args.mode:
        overrides["opspilot_mode"] = args.mode
    settings = Settings(**overrides)
    index = KnowledgeIndex(settings.opspilot_index_dir or settings.opspilot_data_dir / "knowledge", provider_for(settings))
    try:
        if args.command == "ingest":
            result = index.ingest(args.corpus or settings.opspilot_knowledge_dir, rebuild=args.rebuild)
        elif args.command == "evaluate":
            from opspilot.knowledge.evaluation import evaluate
            result = evaluate(index, args.dataset)
        else:
            result = index.status()
        print(json.dumps(result, indent=2))
    finally:
        index.close()


if __name__ == "__main__":
    main()
