// A fresh persisted run for each revision. Never replay an uncertain request.
async function reviseUntilReviewed(snapshot, job, send, progress) {
  const deadline = Date.now() + 16 * 60 * 1000;
  const check = ok => { if (!ok) throw Error('Revision stopped'); };
  const ready = () => !job.stopped && Date.now() < deadline;
  for (let pass = 1; pass <= 3 && ready(); pass++) {
    const review = snapshot.artifacts.at(-1);
    const rejected = snapshot.status === 'blocked' && snapshot.block_code === 'owner_rejected' &&
      snapshot.owner_decision === 'rejected' && Boolean(snapshot.reason?.trim());
    check((rejected || (snapshot.status === 'awaiting_owner' && snapshot.owner_decision === 'pending')) &&
      snapshot.task_id === job.taskId && review?.role === 'reviewer');
    if (!rejected && review.content.verdict === 'approve') break;
    check(rejected || review.content.verdict === 'revise');
    const base = '/taskflow/v2/runs/';
    const parent = snapshot.run_id;
    snapshot = await send(base + parent + '/revise', 'POST', {expected_version:snapshot.version}, 60000);
    check(snapshot.task_id === job.taskId && snapshot.run_id !== parent && snapshot.status === 'planned');
    job.runId = snapshot.run_id;
    const path = base + job.runId;
    for (const action of ['start', 'step', 'step', 'step']) {
      if (!ready()) return snapshot;
      progress(pass, snapshot);
      const prev = snapshot;
      snapshot = await send(path + '/auto-command','POST',{
        action, expected_version:prev.version, idempotency_key:crypto.randomUUID()
      },120000);
      check(snapshot.run_id === job.runId && snapshot.version === prev.version + 1 &&
        snapshot.steps_done === prev.steps_done + Number(action === 'step') &&
        ['running','awaiting_owner'].includes(snapshot.status));
      const latest = await send(path);
      const history = await send(path + '/operations');
      check(latest.version === snapshot.version && history.length === snapshot.steps_done &&
        history.every(op => op.state === 'succeeded'));
    }
    check(snapshot.status === 'awaiting_owner' && snapshot.artifacts.at(-1)?.role === 'reviewer');
  }
  return snapshot;
}
