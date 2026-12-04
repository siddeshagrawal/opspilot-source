"""Read-only remote observations and explicitly human-confirmed LOCAL coordination progress."""
import json
from uuid import uuid5,NAMESPACE_URL

from pydantic import BaseModel,ConfigDict,Field
from opspilot.schemas import ProposedAction,now
from opspilot.services.github import GitHubAdapter,GitHubFailure


class RemoteObservation(BaseModel):
    model_config=ConfigDict(extra='ignore')
    id:int=Field(gt=0)
    number:int=Field(gt=0)
    html_url:str
    state:str=Field(pattern='^(open|closed)$')
    updated_at:str
    closed_at:str|None=None
    labels:list=Field(default_factory=list)


class Lifecycle:
    def __init__(self,service,transport=None):
        self.service=service;self.store=service.store;self.transport=transport
        with self.store.lock,self.store.conn:
            self.store.conn.executescript('''
            CREATE TABLE IF NOT EXISTS issue_observations(id INTEGER PRIMARY KEY,workflow_id TEXT,observed_at TEXT,success INTEGER,payload TEXT,failure TEXT);
            CREATE TABLE IF NOT EXISTS coordination_tasks(id TEXT PRIMARY KEY,workflow_id TEXT,step TEXT,evidence_ids TEXT,status TEXT,note TEXT,updated_by TEXT,updated_at TEXT);
            CREATE TABLE IF NOT EXISTS coordination_updates(id INTEGER PRIMARY KEY,task_id TEXT,status TEXT,note TEXT,actor TEXT,created_at TEXT);
            ''')

    def tasks(self,identifier):
        state=self.store.projection(identifier) or {}
        # Seed only independently reviewed plans, never complete a recommendation automatically.
        current=set()
        if state.get('review',{}).get('verdict')=='acceptable':
            with self.store.lock,self.store.conn:
                for step in state.get('plan',{}).get('grounded_steps',[]):
                    task=str(uuid5(NAMESPACE_URL,identifier+':g'+str(state.get('decision_generation',0))+':task:'+step['recommendation']))
                    current.add(task)
                    self.store.conn.execute("INSERT OR IGNORE INTO coordination_tasks VALUES(?,?,?,?, 'pending','',NULL,NULL)",
                        (task,identifier,step['recommendation'],json.dumps(step['evidence_ids'])))
        with self.store.lock:
            rows=[dict(r) for r in self.store.conn.execute('SELECT * FROM coordination_tasks WHERE workflow_id=? ORDER BY rowid',(identifier,))]
        for row in rows:
            row['evidence_ids']=json.loads(row['evidence_ids']);row['active']=row['id'] in current
        return rows

    def update_task(self,identifier,task_id,update,actor):
        if not any(t['id']==task_id and t['active'] for t in self.tasks(identifier)):raise KeyError(task_id)
        with self.store.lock,self.store.conn:
            row=self.store.conn.execute('SELECT id FROM coordination_tasks WHERE id=? AND workflow_id=?',(task_id,identifier)).fetchone()
            if not row:raise KeyError(task_id)
            self.store.conn.execute('UPDATE coordination_tasks SET status=?,note=?,updated_by=?,updated_at=? WHERE id=?',
                (update.status,update.note,actor,now(),task_id))
            self.store.conn.execute('INSERT INTO coordination_updates(task_id,status,note,actor,created_at) VALUES(?,?,?,?,?)',
                (task_id,update.status,update.note,actor,now()))
        return self.view(identifier)

    def sync(self,identifier):
        row=self.store.execution(identifier)
        if not row or row['mode']!='github' or row['status']!='succeeded':raise ValueError('A confirmed GitHub execution is required')
        action=ProposedAction.model_validate_json(row['action']);result=json.loads(row['result'])
        client=None
        try:
            settings=self.service.settings
            if not settings.github_token or not settings.github_owner or not settings.github_repo:raise GitHubFailure('read_configuration_missing')
            client=GitHubAdapter(settings,transport=self.transport)
            path=client._path(action)+'/'+str(int(result['issue_number']))
            data=client._get(path,{},lambda *args:None)
            observation=RemoteObservation.model_validate(data)
            expected=f'https://github.com/{action.github_owner}/{action.github_repo}/issues/{result["issue_number"]}'
            if observation.id!=result['issue_id'] or observation.number!=result['issue_number'] or observation.html_url!=expected or data.get('pull_request'):
                raise GitHubFailure('issue_identity_mismatch')
            payload=observation.model_dump();failure=None
        except Exception as exc:
            # Never record headers, response bodies, URLs with credentials, or SDK exception text.
            payload=None;failure=exc.category if isinstance(exc,GitHubFailure) else 'invalid_observation'
        finally:
            if client:client.close()
        with self.store.lock,self.store.conn:
            self.store.conn.execute('INSERT INTO issue_observations(workflow_id,observed_at,success,payload,failure) VALUES(?,?,?,?,?)',
                (identifier,now(),int(payload is not None),json.dumps(payload) if payload else None,failure))
        return self.view(identifier)

    def view(self,identifier):
        if self.store.row(identifier) is None:raise KeyError(identifier)
        tasks=self.tasks(identifier)
        with self.store.lock:
            observations=[dict(r) for r in self.store.conn.execute('SELECT * FROM issue_observations WHERE workflow_id=? ORDER BY id',(identifier,))]
            updates=[dict(r) for r in self.store.conn.execute('SELECT u.* FROM coordination_updates u JOIN coordination_tasks t ON t.id=u.task_id WHERE t.workflow_id=? ORDER BY u.id',(identifier,))]
        for item in observations:item['payload']=json.loads(item['payload']) if item['payload'] else None
        last_success=next((item for item in reversed(observations) if item['success']),None)
        return {'tasks':tasks,'task_history':updates,'observations':observations,'last_success':last_success,
            'last_sync':observations[-1] if observations else None,'recovery_verification':'Infrastructure recovery is unverified. Closed tickets and local checklist completion are not telemetry.'}

    def closure(self,identifier):
        lifecycle=self.view(identifier);state=self.store.projection(identifier) or {};ledger=self.store.execution(identifier)
        return {'label':'DRAFT — deterministic closure preparation, not verified incident resolution',
            'incident':state.get('request'),'classification':state.get('classification'),'review':state.get('review',{}).get('verdict'),
            'execution':json.loads(ledger['result']) if ledger and ledger.get('result') else None,
            'execution_state':ledger['status'] if ledger else None,'remote_observation':lifecycle['last_success'],
            'human_confirmed_tasks':[t for t in lifecycle['tasks'] if t['status']=='completed' and t['active']],
            'outstanding_recommendations':[t for t in lifecycle['tasks'] if t['status']!='completed' and t['active']],
            'sources':[{'evidence_id':e['evidence_id'],'document_id':e['document_id'],'version':e['version'],'source_path':e['source_path']} for e in state.get('evidence',[])],
            'unverified':['Incident facts are user-provided unless independently observed','Infrastructure remediation and recovery are not verified','Operator completion notes are human claims, not external tool results']}
