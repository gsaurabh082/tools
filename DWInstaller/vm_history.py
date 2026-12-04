"""Local VM inventory and operation summaries. Never persists credentials or output."""
import json
import sqlite3
from pathlib import Path
from contextlib import contextmanager


class VMHistory:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        try:
            with connection:
                connection.execute('CREATE TABLE IF NOT EXISTS vms (host TEXT PRIMARY KEY, label TEXT NOT NULL DEFAULT \'\')')
                connection.execute('CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, host TEXT NOT NULL, created TEXT NOT NULL, summary TEXT NOT NULL)')
                connection.execute('CREATE INDEX IF NOT EXISTS operations_host ON operations(host,created)')
                yield connection
        finally:
            connection.close()

    def add_vm(self, host, label=''):
        with self.connect() as db:
            db.execute('INSERT INTO vms(host,label) VALUES(?,?) ON CONFLICT(host) DO UPDATE SET label=excluded.label', (host.casefold().rstrip('.'), label))

    def record(self, job):
        keys = ('id','batch_id','host','operation','role','status','progress','created_at','finished_at','exit_code','verify_expect',
                'steps','checkpoint','controlled','windows_username','resume_settings','resume_step','resumed_from_job','refreshed_at','legacy_owner',
                'read_only','process_checked_at','remote_process_running','legacy_before')
        summary = {key: job[key] for key in keys if key in job}
        summary['artifacts'] = {key:value for key,value in job.get('artifacts',{}).items() if key in ('download_file','extraction_dir','installer_file','secrets_file','secrets_state','staging_removed','recovery_directory')}
        metadata=job.get('installer_metadata')
        if metadata:
            summary['installer_metadata']={key:metadata[key] for key in ('version','source') if key in metadata}
        host=job['host'].casefold().rstrip('.')
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO vms(host) VALUES(?)',(host,))
            db.execute('INSERT OR REPLACE INTO operations(id,host,created,summary) VALUES(?,?,?,?)',
                       (job['id'],host,job['created_at'],json.dumps(summary)))

    def interrupted(self):
        with self.connect() as db:
            for key,text in db.execute('SELECT id,summary FROM operations').fetchall():
                item=json.loads(text)
                if item.get('status') in ('queued','running','cancelling','termination_failed'):
                    item['status']='interrupted'
                    item.pop('process_checked_at',None)
                    item.pop('remote_process_running',None)
                    db.execute('UPDATE operations SET summary=? WHERE id=?',(json.dumps(item),key))

    def history(self, host):
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute('SELECT summary FROM operations WHERE host=? ORDER BY created DESC,rowid DESC LIMIT 200',(host.casefold().rstrip('.'),))]

    def recent(self):
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute('SELECT summary FROM operations ORDER BY created DESC,rowid DESC LIMIT 60')][::-1]

    def job(self, job_id):
        with self.connect() as db:
            row=db.execute('SELECT summary FROM operations WHERE id=?',(job_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def search(self, host='', operation=''):
        query='SELECT summary FROM operations'
        args=[]
        if host:
            query+=' WHERE host=?';args.append(host.casefold().rstrip('.'))
        query+=' ORDER BY created DESC,rowid DESC'
        result=[]
        with self.connect() as db:
            for (text,) in db.execute(query,args):
                job=json.loads(text)
                if not operation or job.get('operation')==operation:
                    result.append(job)
                if len(result)>=200:break
        return result

    def list_vms(self):
        with self.connect() as db:
            rows=db.execute('SELECT v.host,v.label,(SELECT summary FROM operations o WHERE o.host=v.host ORDER BY created DESC,rowid DESC LIMIT 1),(SELECT count(*) FROM operations o WHERE o.host=v.host) FROM vms v ORDER BY v.host').fetchall()
            items=[]
            for host,label,latest,count in rows:
                deployment=None
                for (text,) in db.execute('SELECT summary FROM operations WHERE host=? ORDER BY created DESC,rowid DESC',(host,)):
                    candidate=json.loads(text)
                    if candidate.get('operation') in ('install','uninstall','verify'):
                        deployment=candidate
                        break
                items.append({'host':host,'label':label,'latest':json.loads(latest) if latest else None,'last_deployment':deployment,'operation_count':count})
        return items
