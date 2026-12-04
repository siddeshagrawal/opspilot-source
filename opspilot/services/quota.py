"""Persistent LOCAL request accounting, pacing and conservative token reservations.

This cannot know consumption by other clients or guarantee the account's remaining quota.
"""
import json
from contextlib import contextmanager
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from opspilot.services.providers import ProviderRateLimitError, guard_provider

LOCK = threading.Lock()


class RequestControls:
    def __init__(self, settings, kind, model):
        self.settings,self.kind,self.model=settings,kind,model
        self.provider=settings.chat_provider if kind=='chat' else settings.embedding_provider
        self.path=Path(settings.opspilot_provider_data_dir or settings.opspilot_data_dir)/'provider-usage.db'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS provider_requests(id INTEGER PRIMARY KEY, provider TEXT, model TEXT, kind TEXT, started REAL, day TEXT, reserved INTEGER, outcome TEXT, usage TEXT, duration_ms REAL)')

    @contextmanager
    def connection(self):
        db=sqlite3.connect(self.path,timeout=5)
        db.execute('PRAGMA journal_mode=WAL')
        try:
            with db:yield db
        finally:db.close()

    def call(self, operation, reservation, usage_of):
        guard_provider(self.settings,self.provider)
        prefix='gemini_chat_' if self.kind=='chat' else 'gemini_embedding_'
        rpm,tpm,rpd=[getattr(self.settings,prefix+key) for key in ('rpm','tpm','rpd')]
        if reservation>tpm:raise ProviderRateLimitError('Local token reservation exceeds configured minute limit')
        # Account-specific Gemini limits; OpenAI support retains controls but never bypasses zero-spend.
        while True:
            with LOCK, self.connection() as db:
                db.execute('BEGIN IMMEDIATE')
                current=time.time();day=datetime.fromtimestamp(current,timezone.utc).date().isoformat()
                count=db.execute('SELECT count(*) FROM provider_requests WHERE provider=? AND kind=? AND day=?',(self.provider,self.kind,day)).fetchone()[0]
                if count>=rpd:raise ProviderRateLimitError('Local UTC-day request cap reached; no request sent; account quota is unknown')
                recent=db.execute('SELECT started,reserved FROM provider_requests WHERE provider=? AND kind=? AND started>? ORDER BY started',(self.provider,self.kind,current-60)).fetchall()
                wait=max(0,(recent[-1][0]+60/rpm-current) if recent else 0)
                if sum(r[1] for r in recent)+reservation>tpm:wait=max(wait,recent[0][0]+60-current)
                if not wait:
                    identifier=db.execute('INSERT INTO provider_requests(provider,model,kind,started,day,reserved,outcome) VALUES(?,?,?,?,?,?,?)',(self.provider,self.model,self.kind,current,day,reservation,'attempted')).lastrowid
                    break
            time.sleep(min(wait,.25))
        started=time.perf_counter()
        try:
            result=operation();usage=usage_of(result)
        except Exception as exc:
            self.finish(identifier,type(exc).__name__,None,started)
            raise
        self.finish(identifier,'succeeded',usage,started)
        return result

    def finish(self, identifier, outcome, usage, started):
        with self.connection() as db:
            db.execute('UPDATE provider_requests SET outcome=?,usage=?,duration_ms=? WHERE id=?',(outcome,json.dumps(usage) if usage else None,(time.perf_counter()-started)*1000,identifier))
