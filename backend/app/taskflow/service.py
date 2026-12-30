"""Atomic persisted state transitions shared by mock and Hermes planning."""
from contextlib import contextmanager
from hashlib import sha256
import json

from .director import MockDirector, ROLES
from .models import CreateRun, Command, OwnerDecision, RunSnapshot, HermesRunSnapshot, content_model
from .redaction import redact


class FlowError(Exception):
    def __init__(self, code, message, status_code=409):
        super().__init__(message)
        self.code, self.status_code = code, status_code


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def redacted_content(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [redacted_content(v) for v in value]
    if isinstance(value, dict):
        return {k: redacted_content(v) for k, v in value.items()}
    return value


class Taskflow:
    def __init__(self, conn, director=None, *, mode='mock'):
        if mode not in {'mock', 'hermes'}:
            raise ValueError('Unsupported Director mode')
        self.conn = conn
        self.mode = mode
        self.director = director if director is not None else MockDirector()

    def parse_snapshot(self, value):
        return (HermesRunSnapshot if self.mode == 'hermes' else RunSnapshot).model_validate_json(value)

    def validate_content(self, role, value):
        return content_model(self.mode, role).model_validate(redacted_content(value))

    @contextmanager
    def transaction(self, *, write=False):
        # Each request owns a connection. Director execution is outside this lock;
        # only reservation or pure saved-result commit runs in a write transaction.
        self.conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def _run(self, run_id):
        row = self.conn.execute("SELECT * FROM taskflow_runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise FlowError("run_not_found", "Процесс не найден", 404)
        if row['director_mode'] != self.mode:
            raise FlowError('director_mode_mismatch', 'Используйте контракт, соответствующий режиму процесса')
        return dict(row)

    def _snapshot(self, run_id):
        row = self._run(run_id)
        stages = [dict(s) for s in self.conn.execute(
            "SELECT role,position,status FROM taskflow_stages WHERE run_id=? ORDER BY position", (run_id,))]
        artifacts = []
        for a in self.conn.execute("SELECT * FROM taskflow_artifacts WHERE run_id=? ORDER BY id", (run_id,)):
            artifact = dict(artifact_id=a['id'], task_id=a['task_id'], run_id=run_id,
                role=a['role'], type=a['type'], content=json.loads(a['content']),
                input_artifact_ids=json.loads(a['input_artifact_ids']), created_at=a['created_at'])
            if self.mode == 'hermes':
                artifact.update(simulated=False, provenance=json.loads(a['provenance_json']))
            artifacts.append(artifact)
        timeline = [dict(e) for e in self.conn.execute(
            "SELECT id AS event_id,action,from_status,to_status,version,reason,created_at FROM taskflow_events WHERE run_id=? ORDER BY version", (run_id,))]
        fields = ('task_id','status','version','max_steps','steps_done','block_code','reason','owner_decision','created_at','updated_at')
        model = HermesRunSnapshot if self.mode == 'hermes' else RunSnapshot
        return model(run_id=run_id, **{k: row[k] for k in fields}, stages=stages, artifacts=artifacts, timeline=timeline)

    def get(self, run_id):
        with self.transaction():
            return self._snapshot(run_id)

    def list_for_task(self, task_id):
        with self.transaction():
            self._task(task_id)
            ids = [r[0] for r in self.conn.execute("SELECT id FROM taskflow_runs WHERE task_id=? AND director_mode=? ORDER BY id DESC LIMIT 100", (task_id,self.mode))]
            return [self._snapshot(i) for i in ids]

    def list_operations(self, run_id):
        from .operations import StepOperations
        return StepOperations(self).list_for_run(run_id)

    def _task(self, task_id):
        task = self.conn.execute("SELECT description FROM tasks WHERE id=?", (task_id,)).fetchone()
        if task is None:
            raise FlowError("task_not_found", "Задача не найдена", 404)
        return task['description']

    def create(self, task_id, request: CreateRun, *, before_insert=None, creation_reason=""):
        key, fingerprint = digest(request.idempotency_key), digest(request.model_dump())
        with self.transaction(write=True):
            self._task(task_id)
            old = self.conn.execute("SELECT id,creation_request_hash FROM taskflow_runs WHERE task_id=? AND creation_key_hash=?", (task_id,key)).fetchone()
            if old is not None:
                if old['creation_request_hash'] != fingerprint:
                    raise FlowError("idempotency_conflict", "Ключ уже использован с другим запросом")
                return self._snapshot(old['id'])
            if before_insert is not None:
                before_insert()
            binding=getattr(self.director,'binding','') if self.mode=='hermes' else ''
            cur = self.conn.execute("INSERT INTO taskflow_runs(task_id,status,max_steps,creation_key_hash,creation_request_hash,director_mode,director_binding) VALUES(?,'planned',?,?,?,?,?)", (task_id,request.max_steps,key,fingerprint,self.mode,binding))
            run_id = cur.lastrowid
            roles = ROLES if self.mode == 'mock' else (('analyst','architect','developer','reviewer') if request.include_architect else ('analyst','developer','reviewer'))
            self.conn.executemany("INSERT INTO taskflow_stages(run_id,role,position,status) VALUES(?,?,?,'pending')", [(run_id,r,i) for i,r in enumerate(roles)])
            self._event(run_id, 'create', None, 'planned', 1, redact(creation_reason))
            return self._snapshot(run_id)

    def _event(self, run_id, action, previous, status, version, reason):
        self.conn.execute("INSERT INTO taskflow_events(run_id,action,from_status,to_status,version,reason) VALUES(?,?,?,?,?,?)", (run_id,action,previous,status,version,reason))

    def apply(self, run_id, request: Command | OwnerDecision):
        if isinstance(request, Command) and request.action == 'step':
            from .operations import StepOperations
            return StepOperations(self).step(run_id, request)
        with self.transaction(write=True):
            return self._apply_locked(run_id, request)

    def _apply_locked(self, run_id, request):
        owner = isinstance(request, OwnerDecision)
        action = 'owner_' + request.decision if owner else request.action
        fingerprint = digest({'endpoint': 'owner' if owner else 'commands', **request.model_dump()})
        key = digest(request.idempotency_key)
        row = self._run(run_id)
        old = self.conn.execute("SELECT request_hash,response_json FROM taskflow_commands WHERE run_id=? AND key_hash=?", (run_id,key)).fetchone()
        if old is not None:
            if old['request_hash'] != fingerprint:
                raise FlowError("idempotency_conflict", "Ключ уже использован с другим запросом")
            return self.parse_snapshot(old['response_json'])
        operation = self.conn.execute("SELECT request_hash FROM taskflow_operations WHERE run_id=? AND key_hash=?", (run_id,key)).fetchone()
        if operation and operation['request_hash'] != fingerprint:
            raise FlowError("idempotency_conflict", "Ключ уже использован с другим запросом")
        if row['version'] != request.expected_version:
            raise FlowError("stale_version", "Версия изменилась; перечитайте состояние процесса")
        # A new owner decision must target the newest Hermes plan. The preceding
        # idempotency lookup still permits replay of an already committed decision.
        # This check and the transition share the same BEGIN IMMEDIATE transaction.
        if owner and self.mode == 'hermes' and self.conn.execute(
            "SELECT 1 FROM taskflow_runs WHERE task_id=? AND director_mode=? AND id>? LIMIT 1",
            (row['task_id'], self.mode, run_id),
        ).fetchone():
            raise FlowError('superseded_plan', 'Есть более новая версия плана; откройте её для решения')
        if action != 'cancel' and self.conn.execute("SELECT 1 FROM taskflow_operations WHERE run_id=? AND state IN ('running','result_ready','unknown')", (run_id,)).fetchone():
            raise FlowError("operation_pending", "Сначала завершите или разрешите сохранённую операцию")
        return self._commit_action(row, action, redact(request.reason), key, fingerprint)

    def _commit_action(self, row, action, reason, key, fingerprint):
        run_id = row['id']
        before = row['status']
        self._transition(row, action, reason)
        row['version'] += 1
        self.conn.execute("""UPDATE taskflow_runs SET status=?,version=?,steps_done=?,block_code=?,reason=?,owner_decision=?,
                updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?""", tuple(row[k] for k in ('status','version','steps_done','block_code','reason','owner_decision')) + (run_id,))
        if action == 'cancel':
            self.conn.execute("UPDATE taskflow_operations SET cancel_requested=1,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE run_id=? AND state IN ('running','result_ready','unknown')", (run_id,))
        self._event(run_id, action, before, row['status'], row['version'], row['reason'])
        snapshot = self._snapshot(run_id)
        self.conn.execute("INSERT INTO taskflow_commands(run_id,key_hash,request_hash,response_json) VALUES(?,?,?,?)", (run_id,key,fingerprint,snapshot.model_dump_json()))
        return snapshot

    def _stage_status(self, run_id, role, status):
        self.conn.execute("UPDATE taskflow_stages SET status=? WHERE run_id=? AND role=?", (status,run_id,role))

    def _next_role(self, run_id):
        row = self.conn.execute("SELECT role FROM taskflow_stages WHERE run_id=? AND status!='completed' ORDER BY position LIMIT 1", (run_id,)).fetchone()
        return row[0] if row else None

    def _require(self, row, allowed):
        if row['status'] not in allowed:
            raise FlowError("invalid_transition", "Переход недопустим в текущем состоянии")

    def _transition(self, row, action, reason):
        run_id = row['id']
        if action == 'start':
            self._require(row, {'planned'})
            row.update(status='running', reason='', block_code=None)
            self._stage_status(run_id, self._next_role(run_id), 'ready')
        elif action == 'step':
            self._require(row, {'running'})
            self._step(row)
        elif action in {'block', 'fail'}:
            self._require(row, {'running'})
            row.update(status='blocked' if action == 'block' else 'failed', reason=reason,
                block_code='manual' if action == 'block' else 'role_failure')
            self._stage_status(run_id, self._next_role(run_id), row['status'])
        elif action == 'resume':
            self._require(row, {'blocked', 'failed'})
            if self.mode == 'hermes' and row['block_code'] == 'owner_rejected':
                raise FlowError('revision_required', 'Отклонённый план требует нового цикла доработки')
            role = self._next_role(run_id)
            if role is not None and row['steps_done'] >= row['max_steps']:
                raise FlowError('step_limit', 'Лимит шагов исчерпан; продолжение этого процесса запрещено')
            row.update(status='running' if role else 'awaiting_owner', reason='', block_code=None)
            if role:
                self._stage_status(run_id, role, 'ready')
        elif action == 'cancel':
            self._require(row, {'planned', 'running', 'blocked', 'failed', 'awaiting_owner'})
            row.update(status='cancelled', reason=reason, block_code=None)
            self.conn.execute("UPDATE taskflow_stages SET status='cancelled' WHERE run_id=? AND status!='completed'", (run_id,))
        elif action in {'owner_approve', 'owner_reject'}:
            # A previously rejected plan from older releases may lack feedback.
            # Permit a single new refusal event to add the missing reason, not approval of the old plan.
            missing_feedback = (self.mode == 'hermes' and action == 'owner_reject'
                and row['status'] == 'blocked' and row['block_code'] == 'owner_rejected'
                and row['owner_decision'] == 'rejected' and not row['reason'].strip())
            if not missing_feedback:
                self._require(row, {'awaiting_owner'})
            if action == 'owner_approve':
                row.update(status='done', owner_decision='approved', reason=reason, block_code=None)
            else:
                if self.mode == 'hermes' and not reason.strip():
                    raise FlowError('rejection_reason_required', 'Укажите причину отклонения плана', 422)
                row.update(status='blocked', owner_decision='rejected', reason=reason, block_code='owner_rejected')
        else:
            raise FlowError('invalid_action', 'Неизвестная команда', 422)

    def _step(self, row):
        run_id = row['id']
        role = self._next_role(run_id)
        if row['steps_done'] >= row['max_steps']:
            raise FlowError('step_limit', 'Лимит шагов исчерпан')
        inputs = self._snapshot(run_id).artifacts
        row['steps_done'] += 1
        try:
            produced = self.director.produce(role, self._task(row['task_id']), inputs)
            content = produced.model_dump() if hasattr(produced, 'model_dump') else produced
            content = self.validate_content(role, content)
        except Exception:
            # Do not persist arbitrary exception text, credentials or tracebacks.
            message = ('Ошибка Hermes; текстовый артефакт не принят, код и QA не выполнялись'
                       if self.mode == 'hermes' else 'Ошибка Mock Director; реальные действия не выполнялись')
            row.update(status='failed', block_code='role_failure', reason=message)
            self._stage_status(run_id, role, 'failed')
            return
        kind = {'analyst':'requirements','architect':'design','developer':'plan','reviewer':'review'}[role]
        provenance = getattr(self.director, 'provenance', {}) if self.mode == 'hermes' else {}
        self.conn.execute("INSERT INTO taskflow_artifacts(run_id,task_id,role,type,content,input_artifact_ids,provenance_json) VALUES(?,?,?,?,?,?,?)",
            (run_id,row['task_id'],role,kind,content.model_dump_json(),json.dumps([a.artifact_id for a in inputs]),json.dumps(provenance)))
        self._stage_status(run_id, role, 'completed')
        role = self._next_role(run_id)
        row.update(reason='', block_code=None)
        if role is None:
            row['status'] = 'awaiting_owner'
        elif row['steps_done'] >= row['max_steps']:
            row.update(status='blocked', block_code='step_limit', reason='Исчерпан лимит шагов')
            self._stage_status(run_id, role, 'blocked')
        else:
            self._stage_status(run_id, role, 'ready')
