"""Credential-safe deterministic HTTP probe, executed INSIDE the private test container."""
import json
import os
from pathlib import Path
import secrets
import sys
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError


def call(method,path,data=None,reviewer=False):
    token=os.environ['REVIEWER_AUTH_TOKEN' if reviewer else 'APP_AUTH_TOKEN']
    headers={'Authorization':'Bearer '+token,'Content-Type':'application/json','Idempotency-Key':secrets.token_hex(12)}
    request=Request('http://127.0.0.1:8000'+path,data=json.dumps(data).encode() if data is not None else None,headers=headers,method=method)
    with urlopen(request,timeout=90) as response:return json.load(response)


def main():
    assert os.environ['OPSPILOT_MODE']=='deterministic' and os.environ['EXECUTION_MODE']=='dry_run'
    saved=Path('/var/lib/opspilot/hosted-approval-verification.json')
    if sys.argv[1]=='pause':
        accepted=call('POST','/workflow-jobs',{'title':'Linux HTTP restart verification','service':'Aurora API','description':'Post-deployment HTTP 503 and latency; synthetic coordination only. No infrastructure changes authorized.'})
        identifier=accepted['workflow_id'];until=time.monotonic()+120
        while time.monotonic()<until:
            view=call('GET','/workflows/'+identifier)
            if view['status']=='awaiting_approval' and view['job']['status']=='paused':break
            if view['status'] in {'failed','blocked'}:raise RuntimeError('Deterministic workflow did not reach approval')
            time.sleep(.2)
        else:raise RuntimeError('Approval wait timed out')
        assert view['execution'] is None
        saved.write_text(json.dumps({'workflow_id':identifier,'action_hash':view['pending_action_hash']}))
        print(json.dumps({'workflow_id':identifier,'status':'awaiting_approval','execution_records_before_approval':0}))
    else:
        recorded=json.loads(saved.read_text());identifier=recorded['workflow_id'];path='/workflows/'+identifier
        view=call('GET',path);assert view['status']=='awaiting_approval' and view['pending_action_hash']==recorded['action_hash']
        decision={'decision':'approved','action_hash':recorded['action_hash']}
        try:call('POST',path+'/decision',decision,reviewer=True)
        except HTTPError as error:assert error.code==403
        else:raise AssertionError('Reviewer write accepted')
        done=call('POST',path+'/decision',decision)
        assert done['status']=='completed' and done['execution']['status']=='simulated'
        try:call('POST',path+'/decision',decision)
        except HTTPError as error:assert error.code==409
        else:raise AssertionError('Duplicate approval accepted')
        assert call('GET',path,reviewer=True)['status']=='completed'
        print(json.dumps({'workflow_id':identifier,'restart_resumed':True,'execution':'simulated','reviewer_write':403,'duplicate_approval':409,'external_writes':0,'live_calls':0}))


if __name__=='__main__':main()
