"""Read-only evidence after replacement of the Linux verification container."""
import json
from pathlib import Path
import sqlite3
import argparse


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--directory');args=parser.parse_args()
    report=json.loads(Path('/var/lib/opspilot/linux-verification.json').read_text())
    directory=Path(args.directory or report['checkpoint_and_ledger_directory'])
    with sqlite3.connect('file:'+str(directory/'application.db')+'?mode=ro',uri=True) as db:
        rows=db.execute('SELECT status FROM executions WHERE workflow_id=?',(report['workflow_id'],)).fetchall()
        assert rows==[('simulated',)],rows
    with sqlite3.connect('file:'+str(directory/'checkpoints.db')+'?mode=ro',uri=True) as db:
        assert db.execute('SELECT count(*) FROM checkpoints WHERE thread_id=?',(report['workflow_id'],)).fetchone()[0]>0
    from opspilot.knowledge.index import KnowledgeIndex
    from opspilot.knowledge.embeddings import DeterministicEmbeddings
    index=KnowledgeIndex(directory/'knowledge',DeterministicEmbeddings())
    try:assert index.status()['ready']
    finally:index.close()
    report['replacement_container_persistence']=True
    report['verified_directory']=str(directory)
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
