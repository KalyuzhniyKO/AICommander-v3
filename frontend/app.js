let autoPlan = null;
let ownerFeedbackContext = null;
let mode = 'mock', operations = [], operationError = false, hermesCapabilities = null, hermesHistoryReady = false;
const isHermes = () => mode === 'hermes';
const flowRoot = () => isHermes() ? '/taskflow/v2' : '/taskflow';
const ownerPlanning = () => hermesHistoryReady && hermesCapabilities?.owner_controls_version === 1 && hermesCapabilities?.runtime_budget_guarded === true;
const modelPlanning = () => ownerPlanning() && hermesCapabilities?.configured === true;
const unsettled = () => operationError || operations.some(op => ['running','result_ready','unknown'].includes(op.state));
let task = null, tasks = [], projects = [], runs = [], run = null, busy = false, pending = null;
const el = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const labels = {planned:'Запланирован', running:'Готов к следующему шагу', failed:'Ошибка', blocked:'Заблокирован', awaiting_owner:'Ожидает решения', done:'План согласован', cancelled:'Отменён', pending:'Ожидает', ready:'Готов', completed:'Завершён', analyst:'Аналитик', architect:'Архитектор', developer:'Разработчик', create:'Создание', start:'Запуск', step:'Шаг', block:'Пауза', resume:'Продолжение', fail:'Ошибка', cancel:'Отмена', owner_approve:'Подтверждение', owner_reject:'Отклонение',
  reviewer:'Ревьюер плана', review:'Ревью плана', requirements:'Требования', design:'Проект', plan:'План'};
const enLabels = {planned:'Planned', running:'Ready for next step', failed:'Failed', blocked:'Blocked',
 awaiting_owner:'Awaiting owner decision', done:'Mock plan approved', cancelled:'Cancelled',
 pending:'Pending', ready:'Ready', completed:'Completed', analyst:'Analyst', architect:'Architect',
 developer:'Developer', create:'Created', start:'Started', step:'Step', block:'Paused',
 resume:'Resumed', fail:'Failed', cancel:'Cancelled', owner_approve:'Approved', owner_reject:'Rejected',
 reviewer:'Plan reviewer', review:'Plan review', requirements:'Requirements', design:'Design', plan:'Plan'};
const label = key => isHermes() && key === 'running' ? (panelLocale.language === 'en' ? 'Active process' : 'Процесс активен') : isHermes() && key === 'done' ? (panelLocale.language === 'en' ? 'Planning artifacts approved' : 'План согласован') : panelLocale.language === 'en' ? (enLabels[key] || labels[key] || key) : (labels[key] || key);
const tr = value => panelLocale.tr(value);
let cachedModels = null;
async function api(path, method = 'GET', payload, timeoutMs = 15000) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const options = {method, signal:controller.signal, credentials:'same-origin', headers:{'Content-Type':'application/json','X-AICommander-Request':'1'}};
    if (payload !== undefined) options.body = JSON.stringify(payload);
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) {
      const detail = data.detail;
      const error = new Error(typeof detail === 'string' ? detail : detail?.message || 'Некорректный запрос');
      error.httpStatus = response.status;
      throw error;
    }
    return data;
  } finally { clearTimeout(timeout); if(method!=='GET')document.dispatchEvent(new Event('spend-refresh')); }
}
function status(text, kind = 'info') {
  // Read-only actions cannot be presented as confirmed writes.
  const box = el('status');
  box.dataset.statusKey = text;
  box.dataset.statusKind = kind;
  box.textContent = tr(text);
  box.classList.toggle('success', kind === 'success');
  box.classList.toggle('error', kind === 'error');
}
const stageRoleName = role => !isHermes() && role === 'developer'
  ? (panelLocale.language === 'en' ? 'Developer plan' : 'План разработчика')
  : label(role);
const stageCompletionName = stage => !isHermes() && stage.role === 'developer' && stage.status === 'completed'
  ? (panelLocale.language === 'en' ? 'Plan ready' : 'План готов')
  : label(stage.status);
function needsRevision(r) {
  return r?.status==='awaiting_owner' && r.owner_decision==='pending' &&
    r.artifacts?.at(-1)?.role==='reviewer' && r.artifacts.at(-1).content.verdict==='revise';
}
const ownerRevisionSupported = () => isHermes() && hermesCapabilities?.owner_revision_version === 1;
function needsOwnerRevision(r) {
  return ownerRevisionSupported() && r?.status === 'blocked' && r.block_code === 'owner_rejected' &&
    r.owner_decision === 'rejected' && Boolean(r.reason?.trim()) && r.artifacts?.at(-1)?.role === 'reviewer';
}
const currentPlan = () => !isHermes() || Boolean(run && runs[0]?.run_id === run.run_id);
function controls() {
  const locked = busy || Boolean(pending), state = run?.status;
  const manage = !isHermes() || modelPlanning(), owner = !isHermes() || ownerPlanning();
  const unresolved = isHermes() && unsettled();
  const automatic = isHermes() && manage && hermesCapabilities?.free_auto_planning_version === 1;
  el('autoPlan').hidden = !automatic;
  const ownerRevise = automatic && needsOwnerRevision(run);
  const revise = automatic && (needsRevision(run) || ownerRevise);
  el('revisionOption').hidden = !automatic || !['planned','running'].includes(state);
  el('autoRevision').disabled = locked;
  el('revisionLabel').textContent = autoCopy('Исправлять по ревью (до 9 дополнительных бесплатных запросов)', 'Revise after review (up to 9 extra free calls)');
  el('autoPlan').disabled = locked || unresolved || !currentPlan() || (!revise && (!['planned','running'].includes(state) || run.steps_done >= run.max_steps));
  el('stopAutoPlan').hidden = !autoPlan;
  el('stopAutoPlan').disabled = !autoPlan || autoPlan.stopped;
  el('autoPlan').textContent = ownerRevise ? autoCopy('Доработать отклонённый план (бесплатно)', 'Revise rejected plan (free only)') : revise ? autoCopy('Исправить и перепроверить (до 9 бесплатных запросов)', 'Revise and review (up to 9 free calls)') : autoCopy('Автоплан (только бесплатно)', 'Auto-plan (free only)');
  el('stopAutoPlan').textContent = autoCopy('Остановить автоплан', 'Stop auto-plan');
  el('flowMode').disabled = locked;
  el('processActionsHeading').parentElement.classList.toggle('hermes-actions', isHermes() && !manage);
  el('projectSelect').disabled = locked;
  el('maxSteps').disabled = locked || !manage;
  el('maxSteps').parentElement.hidden = !manage;
  el('runSelect').parentElement.parentElement.classList.toggle('hermes-settings', !manage);
  el('architectSetting').hidden = !isHermes() || !manage;
  el('includeArchitect').disabled = locked;
  for (const id of ['newRun','runTask','stepTask','pauseTask']) el(id).hidden = !manage;
  for (const id of ['approveTask','rejectTask']) el(id).hidden = !owner;
  el('runSelect').disabled = locked;
  el('newRun').disabled = locked || !manage || !task || (unresolved && !['cancelled','done'].includes(state));
  el('runTask').disabled = locked || !manage || unresolved || (ownerRevisionSupported() && run?.block_code === 'owner_rejected') || !['planned','blocked','failed'].includes(state) || (['blocked','failed'].includes(state) && run.steps_done >= run.max_steps && run.stages.some(s => s.status !== 'completed'));
  el('runTask').textContent = state === 'planned' ? tr('Запустить процесс') : tr('Продолжить / Повторить');
  el('stepTask').disabled = locked || !manage || unresolved || state !== 'running';
  el('pauseTask').disabled = locked || !manage || unresolved || state !== 'running';
  el('stopTask').disabled = locked || !['planned','running','blocked','failed','awaiting_owner'].includes(state);
  el('approveTask').disabled = locked || !owner || unresolved || !currentPlan() || state !== 'awaiting_owner';
  const missingFeedback = ownerRevisionSupported() && state === 'blocked' &&
    run.block_code === 'owner_rejected' && run.owner_decision === 'rejected' && !run.reason?.trim();
  const ownerFeedback = ownerRevisionSupported() && owner && currentPlan() && (state === 'awaiting_owner' || missingFeedback);
  el('ownerRejectFields').hidden = !ownerFeedback;
  el('ownerRejectReason').disabled = locked || unresolved;
  el('ownerRejectReason').required = ownerFeedback;
  el('rejectTask').disabled = locked || !owner || unresolved || !currentPlan() || (state !== 'awaiting_owner' && !missingFeedback) ||
    (ownerFeedback && !el('ownerRejectReason').value.trim());
  el('ownerRejectLabel').textContent = autoCopy('Причина отклонения (обязательно)', 'Reason for rejection (required)');
  el('ownerRejectReason').placeholder = autoCopy('Что не подходит и что изменить?', 'What is wrong and what should change?');
  if (missingFeedback) el('rejectTask').textContent = autoCopy('Добавить причину и доработать', 'Add reason and revise');
  el('ownerRejectHint').textContent = autoCopy('Причина сохранится в истории. При доступном бесплатном маршруте начнётся новый цикл, без платных запросов.', 'The reason is saved in history. A new cycle starts if a free route is available; no paid requests.');
  el('retryRequest').hidden = !pending;
  el('retryRequest').disabled = busy || !pending;
  el('retryRequest').textContent = pending?.response
    ? autoCopy('Повторить синхронизацию', 'Retry sync')
    : autoCopy('Повторить запрос', 'Retry request');
  document.querySelectorAll('#projectForm button[type="submit"], #taskForm button[type="submit"], [data-task]').forEach(button => button.disabled = locked);
}

async function action(fn, writes = false) {
  if (busy) return;
  busy = true; controls();
  if (writes) status('Сохранение…');
  try {
    await fn();
    status(writes ? 'Все изменения сохранены' : 'Данные обновлены', writes ? 'success' : 'info');
  } catch (error) { status(error.message, 'error'); }
  finally { busy = false; controls(); }
}
function renderTasks() {
  el('taskList').innerHTML = tasks.filter(t => String(t.project_id) === el('projectSelect').value).map(t =>
    `<button class="task-choice ${task?.id === t.id ? 'selected' : ''}" data-task="${t.id}">${esc(t.title)}<small>${esc(isHermes() ? (panelLocale.language === 'en' ? 'Open Hermes history' : 'Открыть историю Hermes') : t.flow_status ? label(t.flow_status) : tr('Нет taskflow'))}</small></button>`).join('') || `<p>${esc(tr('Пока нет задач.'))}</p>`;
  el('taskList').querySelectorAll('[data-task]').forEach(button => { button.disabled = busy || Boolean(pending); button.onclick = () => action(() => selectTask(Number(button.dataset.task))); });
}
// The thread is a *view* of persisted taskflow snapshots. No invented LLM chat,
 // shell execution, model call, or QA report is generated here.
function renderDirector() {
  const thread = el('directorMessages');
  if (!thread) return;
  const en = panelLocale.language === 'en';
  const bubble = (kind, heading, content) =>
    `<article class="chat-bubble ${kind}"><strong>${esc(heading)}</strong><p>${esc(content)}</p></article>`;
  if (!task) {
    thread.innerHTML = bubble('mock', isHermes() ? 'Hermes' : 'Mock Director',
      isHermes() ? (en ? 'Select a task to view stored Hermes planning.' : 'Выбери задачу для просмотра сохранённого планирования Hermes.') : en ? 'Select a task to view its saved mock workflow.' : 'Выбери задачу, чтобы увидеть сохранённый mock-процесс.');
    return;
  }
  const messages = [bubble('owner', en ? 'Owner · saved requirement' : 'Владелец · сохранённое требование', task.description)];
  if (!run) {
    messages.push(bubble('mock', isHermes() ? 'Hermes' : 'Mock Director',
      isHermes() ? (modelPlanning() ? (en ? 'No saved Hermes run. Create a planning run; this does not call models.' : 'Нет сохранённого процесса Hermes. Создайте процесс планирования; это не вызывает модели.') : (en ? 'No stored Hermes runs for this task. Model launch is unavailable in this panel.' : 'У задачи нет сохранённых процессов Hermes. Запуск моделей из панели недоступен.')) : en ? 'No run selected. Create a run; this does not contact Hermes or execute code.'
         : 'Процесс не выбран. Создай процесс; это не вызывает Hermes и не исполняет код.'));
  } else {
    const state = isHermes()
      ? (en ? `Saved planning status: ${runLabel()}. Steps ${run.steps_done}/${run.max_steps}. Code and QA were not executed.` : `Сохранённое планирование: ${runLabel()}. Шаги ${run.steps_done}/${run.max_steps}. Код и QA не выполнялись.`)
      : en
      ? `Saved status: ${label(run.status)}. Steps ${run.steps_done}/${run.max_steps}. This is only a mock process; no real coding or QA occurred.`
      : `Сохранённый статус: ${label(run.status)}. Шаги ${run.steps_done}/${run.max_steps}. Это только mock-процесс, реальное программирование и QA не выполнялись.`;
    messages.push(bubble('mock', isHermes() ? (en ? 'Hermes · saved state' : 'Hermes · сохранённое состояние') : en ? 'Mock Director · saved state' : 'Mock Director · сохранённое состояние', state));
    for (const artifact of run.artifacts || []) {
      const description = en
        ? `Stored typed artifact: ${artifact.type}. Open the artifact panel below for the actual content. Not a verified code change.`
        : `Сохранён типизированный артефакт: ${artifact.type}. Фактическое содержимое ниже в блоке артефактов. Это не подтверждённое изменение кода.`;
      messages.push(bubble('artifact', `${label(artifact.role)} · #${artifact.artifact_id}`, description));
    }
  }
  thread.innerHTML = messages.join('');
}

function runLabel(snapshot = run) {
  if (isHermes() && snapshot?.status === 'running') return panelLocale.language === 'en' ? 'Active process' : 'Процесс активен';
  if (isHermes() && snapshot?.status === 'done') return panelLocale.language === 'en' ? 'Planning artifacts approved' : 'План согласован';
  return label(snapshot?.status);
}
function renderMode() {
  // Restore translated static Mock copy before applying Hermes-only copy.
  panelLocale.apply();
  const en = panelLocale.language === 'en';
  el('modeHint').textContent = !isHermes() ? '' : modelPlanning()
    ? (en ? 'Hermes planning controls are enabled. Every model step passes the runtime budget gate; code and QA are not executed.' : 'Доступно управление планированием Hermes. Каждый шаг модели проходит проверку бюджета; код и QA не выполняются.')
    : ownerPlanning() ? (en ? 'Stored plan decisions and cancellation are available. New Hermes execution is not configured.' : 'Доступны решения по сохранённому плану и отмена. Новый запуск Hermes не настроен.')
    : (en ? 'Management capabilities are unconfirmed: history and cancellation only.' : 'Возможности управления не подтверждены: только история и отмена.');
  el('operationPanel').hidden = !isHermes();
  if (!isHermes()) return;
  document.querySelector('.notice.warning').textContent = en
    ? 'Hermes · stored planning artifacts. Code, task tests and deployment were not executed. Viewing history does not call models.'
    : 'Hermes · сохранённые артефакты планирования. Код, тесты задач и deploy не выполнялись. Просмотр истории не вызывает модели.';
  el('actionHint').textContent = modelPlanning() ? (en ? 'Next step explicitly calls the configured model only within the approved budget. Approval accepts planning artifacts only. Unknown operations are never automatically restarted.' : 'Следующий шаг явно вызывает настроенную модель только в разрешённом бюджете. Согласование принимает только артефакты планирования. Неизвестные операции автоматически не повторяются.') : (en ? 'Cancellation is final. Plan approval does not verify code or tests. Unknown operations are never automatically restarted.' : 'Отмена окончательная. Согласование плана не подтверждает код или тесты. Неизвестные операции автоматически не повторяются.');
  el('approveTask').textContent = en ? 'Approve plan' : 'Согласовать план';
  el('rejectTask').textContent = ownerRevisionSupported() ? (en ? 'Reject and revise' : 'Отклонить и доработать') : (en ? 'Reject plan' : 'Отклонить план');
  el('architectSettingLabel').textContent = en ? 'Include Architect in the new plan (one additional model step)' : 'Добавить архитектора к новому плану (дополнительный шаг модели)';
  el('directorHeading').textContent = en ? 'Hermes · saved activity' : 'Hermes · сохранённый ход работы';
  el('directorDisclaimer').textContent = en ? 'Only stored events and artifacts are shown. A planning review is not a code or test review.' : 'Показаны только сохранённые события и артефакты. Ревью плана не является проверкой кода или тестов.';
  el('directorMessages').setAttribute('aria-label', en ? 'Hermes process history' : 'История процесса Hermes');
  document.querySelector('label[for="commentText"]').textContent = en ? 'Planning decision or cancellation comment' : 'Комментарий к решению по плану или отмене';
  el('artifactsHeading').textContent = en ? 'Planning artifacts · Hermes' : 'Артефакты планирования · Hermes';
}
function renderOperations() {
  const en = panelLocale.language === 'en';
  const names = en
    ? {running:'In progress',result_ready:'Result saved, awaiting commit',unknown:'Outcome unknown',succeeded:'Committed',failed:'Failed',discarded:'Discarded'}
    : {running:'Выполняется',result_ready:'Результат сохранён, ожидает фиксации',unknown:'Исход неизвестен',succeeded:'Зафиксирована',failed:'Ошибка',discarded:'Отброшена'};
  el('operations').innerHTML = operations.map(op => `<article class="operation"><strong>${esc(label(op.role))} · ${esc(names[op.state] || op.state)}</strong><p>${esc(op.id)}</p><p>${esc(op.cancel_requested ? (en ? 'Cancellation requested' : 'Отмена запрошена') : '')}</p><small>${esc(op.updated_at)}</small></article>`).join('') || `<p>${esc(operationError ? (en ? 'Could not read operations.' : 'Не удалось прочитать операции.') : en ? 'No stored operations.' : 'Сохранённых операций нет.')}</p>`;
  el('operationHint').textContent = operationError ? (en ? 'Operation status unavailable. Refresh before taking further action.' : 'Статус операций недоступен. Обновите данные перед дальнейшими действиями.') : (operations.some(op => op.state === 'unknown')
    ? (en ? 'The call may have been sent. Automatic retry is blocked. After confirming the worker stopped, an operator must resolve the outcome. Cancellation does not resolve an unknown outcome.' : 'Вызов мог быть отправлен. Автоматический повтор запрещён. После подтверждения остановки worker оператор должен разрешить исход. Отмена не разрешает неизвестный исход.')
    : en ? 'Refresh to read the latest state. Viewing and switching languages never restart operations.' : 'Обновите данные для актуального состояния. Просмотр и смена языка не перезапускают операции.');
}
// Traffic lights are derived exclusively from the selected run snapshot and saved
// operation metadata. A completed Hermes Reviewer means plan review, never code QA.
function renderProgress() {
  const en = panelLocale.language === 'en';
  const stateNames = en
    ? {pending:'Not started',active:'In progress',completed:'Completed',error:'Blocked / failed',
        waiting:'Awaiting owner',unknown:'Outcome unknown'}
    : {pending:'Не начато',active:'Выполняется',completed:'Завершено',error:'Ошибка / блокировка',
        waiting:'Ожидает владельца',unknown:'Исход неизвестен'};
  const items = [];
  const add = (name, state, stateText) => {
    const safe = Object.hasOwn(stateNames, state) ? state : 'pending';
    items.push(`<li class="stage-indicator" data-state="${safe}"><span>${esc(name)}<br><small>${esc(stateText || stateNames[safe])}</small></span></li>`);
  };
  if (!task) {
    add(en ? 'Task' : 'Задача', 'pending');
  } else {
    add(en ? 'Task created' : 'Задача создана', 'completed');
    if (run) {
      for (const stage of run.stages || []) {
        const unknownOperation = isHermes() && operations.some(op => op.role === stage.role && op.state === 'unknown');
        const stageStatus = unknownOperation ? 'unknown'
          : stage.status === 'completed' ? 'completed'
          : ['failed','blocked','cancelled'].includes(stage.status) ? 'error'
          : stage.status === 'ready' && run.status === 'running' ? 'active' : 'pending';
        add(stageRoleName(stage.role), stageStatus,
          !isHermes() && stage.role === 'developer' && stageStatus === 'completed'
            ? (en ? 'Plan ready' : 'План готов') : null);
      }
      const ownerState = run.status === 'awaiting_owner' ? 'waiting'
        : run.status === 'done' ? 'completed'
        : run.owner_decision === 'rejected' ? 'error' : 'pending';
      add(en ? 'Owner decision' : 'Решение владельца', ownerState);
      add(en ? 'Plan result' : 'План готов',
        run.status === 'done' ? 'completed' : ['failed','cancelled'].includes(run.status) ? 'error' : 'pending');
    }
  }
  el('stageProgress').innerHTML = items.join('');

  const unknown = isHermes() && operations.some(op => op.state === 'unknown');
  const opUnavailable = isHermes() && operationError;
  el('stageSummary').textContent = !task ? (en ? 'Select a task.' : 'Выбери задачу.')
    : !run ? (en ? 'No run selected; execution status unavailable.' : 'Процесс не выбран; данных о выполнении нет.')
    : unknown ? (en ? 'Operation outcome unknown — do not retry automatically.' : 'Исход операции неизвестен — автоматический повтор запрещён.')
    : opUnavailable ? (en ? 'Operation state unavailable; no completion is assumed.' : 'Состояние операций недоступно; завершение не подтверждено.')
    : `${isHermes() ? 'Hermes · ' : 'Mock Director · '}${runLabel()}. ${en ? 'Steps' : 'Шаги'} ${run.steps_done}/${run.max_steps}. ${en ? 'Planning only; code and QA not verified.' : 'Только планирование; код и QA не проверены.'}`;

  const entries = [
    [en ? 'Source' : 'Источник', isHermes() ? 'Hermes · planning' : 'Mock Director'],
    [en ? 'Task ID' : 'ID задачи', task?.id],
    [en ? 'Run ID' : 'ID процесса', run?.run_id],
    [en ? 'Run status' : 'Статус процесса', run ? runLabel() : null],
    [en ? 'Step counter' : 'Шаги', run ? `${run.steps_done}/${run.max_steps}` : null],
    [en ? 'Current role' : 'Текущая роль', run?.stages?.find(stage => stage.status === 'ready')?.role
      ? label(run.stages.find(stage => stage.status === 'ready').role) : null],
    [en ? 'Last saved action' : 'Последнее событие',
      run?.timeline?.length ? label(run.timeline[run.timeline.length - 1].action) : null],
    [en ? 'Operation ID' : 'ID операции', isHermes() && !operationError && operations.length ? operations[operations.length - 1].id : null],
    [en ? 'Operation state' : 'Состояние операции', isHermes() ?
      operationError ? (en ? 'Unavailable' : 'Недоступно') :
      operations.length ? ({running:en?'In progress':'Выполняется',
        result_ready:en?'Result saved':'Результат сохранён',
        unknown:en?'Unknown outcome':'Исход неизвестен',
        succeeded:en?'Committed':'Зафиксировано',
        failed:en?'Failed':'Ошибка',
        discarded:en?'Discarded':'Отброшено'}[operations[operations.length - 1].state] || (en?'Unknown':'Неизвестно')) : null : null],
    [en ? 'Code execution / QA' : 'Исполнение кода / QA', en ? 'Not verified' : 'Не проверено']
  ];
  const fallback = en ? 'No data' : 'Нет данных';
  el('processDiagnostics').innerHTML = entries.map(([name, value]) =>
    `<div><dt>${esc(name)}</dt><dd>${esc(value === null || value === undefined ? fallback : value)}</dd></div>`).join('');
}

function renderDetail() {
  const feedbackContext = JSON.stringify([mode, task?.id ?? null, run?.run_id ?? null]);
  if (feedbackContext !== ownerFeedbackContext) {
    el('ownerRejectReason').value = '';
    ownerFeedbackContext = feedbackContext;
  }
  if (!autoPlan) {
    el('autoRevision').checked = false;
    el('autoPlanStatus').hidden = true;
  }
  window.panelCurrentTaskId=task?.id??null;
  window.panelCurrentRunId=run?.run_id??null;
  window.panelExecutionMode=mode;
  document.dispatchEvent(new CustomEvent('panel-task-change',{detail:{taskId:task?.id??null,runId:run?.run_id??null,version:run?.version??null,mode}}));
  renderMode();
  el('taskTitle').textContent = task?.title || tr('Выбери задачу');
  el('taskMeta').textContent = run ? (panelLocale.language === 'en' ? `Task #${task.id} · Run #${run.run_id} · ${runLabel()} · Version ${run.version} · Steps ${run.steps_done}/${run.max_steps}` : `Задача #${task.id} · Процесс #${run.run_id} · ${runLabel()} · Версия ${run.version} · Шаги ${run.steps_done}/${run.max_steps}`) : tr('Процесс не выбран');
  if (run && !currentPlan()) el('taskMeta').textContent += autoCopy(' · Историческая версия', ' · Historical version');
  el('description').textContent = task?.description || '';
  el('runSelect').innerHTML = runs.map(r => `<option value="${r.run_id}">#${r.run_id} · ${esc(runLabel(r))}</option>`).join('');
  if (run) el('runSelect').value = run.run_id;
  const creationReason = run?.timeline?.find(event => event.action === 'create')?.reason || '';
  const rejectionPrefix = 'Предыдущий вариант отклонён: ';
  const revisionFeedback = isHermes() && creationReason.startsWith(rejectionPrefix)
    ? creationReason.slice(rejectionPrefix.length) : '';
  const currentReason = run?.reason || (revisionFeedback ? '' : creationReason);
  el('flowReason').textContent = [currentReason,
    revisionFeedback ? autoCopy('Замечание владельца: ', 'Owner feedback: ') + revisionFeedback : ''
  ].filter(Boolean).join(' · ');
  el('roleBoard').innerHTML = (run?.stages || []).map(s => `<article class="role"><strong>${esc(stageRoleName(s.role))}</strong><p>${esc(stageCompletionName(s))}</p></article>`).join('');
  el('artifacts').innerHTML = (run?.artifacts || []).map(a => `<details><summary>${esc(label(a.role))} · ${esc(a.type)} · #${a.artifact_id} · ${isHermes() ? 'Hermes · '+esc(panelLocale.language === 'en' ? 'planning only' : 'только планирование') : 'mock'}</summary><p>${esc(tr('Входы:'))} ${esc(a.input_artifact_ids.join(', ') || tr('нет'))} · ${esc(a.created_at)}</p>${isHermes() && a.provenance ? `<p class="provenance">${esc(a.provenance.origin)} · ${esc(a.provenance.model_id)}<br>SDK: ${esc(a.provenance.sdk_commit)}<br>Operation: ${esc(a.provenance.operation_id)}<br>Input SHA-256: ${esc(a.provenance.input_sha256)}</p>` : ''}<pre>${esc(JSON.stringify(a.content,null,2))}</pre></details>`).join('') || `<p>${esc(tr('Артефактов пока нет.'))}</p>`;
  el('decisions').innerHTML = (run?.timeline || []).map(e => `<p>v${e.version} · ${esc(label(e.action) || e.action)} → ${esc(label(e.to_status))} · ${esc(e.created_at)}<br>${esc(e.reason)}</p>`).join('') || `<p>${esc(tr('Событий пока нет.'))}</p>`;
  el('rounds').innerHTML = (task?.rounds || []).map(r => `<article class="round-card"><h4>${esc(panelLocale.language === 'en' ? 'Legacy round' : 'Legacy раунд')} ${r.round_number}</h4>` + r.role_outputs.map(o => `<details><summary>${esc(o.role)} · ${esc(o.status)}</summary><pre>${esc(o.output)}</pre></details>`).join('') + '</article>').join('') || `<p>${esc(tr('Legacy-раундов нет.'))}</p>`;
  controls(); renderTasks(); renderDirector(); renderOperations(); renderProgress(); renderCachedModels();
}
async function selectTask(id, selectedRun) {
  if(isHermes()){hermesHistoryReady=false;hermesCapabilities=null;}
  const [selectedTask, selectedRuns] = await Promise.all([api('/tasks/' + id), api(`${flowRoot()}/tasks/${id}/runs`)]);
  task = selectedTask; runs = selectedRuns;
  run = runs.find(r => r.run_id === selectedRun) || runs[0] || null;
  operations = []; operationError = false;
  if (isHermes()) {
    hermesHistoryReady = true;
    try { hermesCapabilities = await api('/taskflow/v2/capabilities'); }
    catch (error) { hermesCapabilities = null; }
  }
  if (isHermes() && run) {
    try { operations = await api(`${flowRoot()}/runs/${run.run_id}/operations`); }
    catch (error) { operationError = true; }
  }
  renderDetail();
}
async function refreshTasks() {
  tasks = await api('/tasks');
  if (task) await selectTask(task.id, run?.run_id);
  else renderTasks();
}
function renderCachedModels() {
  if (!cachedModels) return;
  el('cost').textContent = isHermes() ? (panelLocale.language === 'en' ? 'Stored planning artifacts are not a cost report. See Budget and spending for API accounting.' : 'Артефакты планирования не являются отчётом о затратах. Учёт API показан в разделе «Бюджет и расходы».') : (panelLocale.language === 'en' ? 'Mock Director does not call models. API accounting is shown under Budget and spending.' : 'Mock Director не вызывает модели. Учёт API показан в разделе «Бюджет и расходы».');
  el('models').innerHTML = (isHermes() ? [] : cachedModels.models).map(m => `<p>${esc(m.role)} · ${esc(m.model_id)} · ${esc(m.status === 'blocked_budget' ? (panelLocale.language === 'en' ? 'Budget blocked' : 'Заблокировано бюджетом') : m.status)}</p>`).join('') || `<p>${esc(isHermes() ? (panelLocale.language === 'en' ? 'Provider availability and quotas are not checked in this view.' : 'Доступность провайдеров и квоты в этом режиме не проверяются.') : tr('В legacy-раундах модели ещё не вызывались.'))}</p>`;
}
async function refreshModels() {
  cachedModels = await api('/panel/status');
  renderCachedModels();
}
function renderProjects(selected) {
  el('projectSelect').innerHTML = projects.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('');
  if (selected) el('projectSelect').value = selected;
}
async function sendPending() {
  const request = pending;
  const ownerDecision = isHermes() && request.path.endsWith('/owner-decision');
  // Keep a confirmed response in memory until its read-only synchronization
  // succeeds. A retry after a lost GET must never send another mutation.
  if (!request.response) {
    // A manual Hermes step can take the same 90 s as its automatic counterpart.
    const modelStep = request.path.startsWith('/taskflow/v2/runs/') &&
      request.path.endsWith('/commands') && request.body.action === 'step';
    try { request.response = await api(request.path,'POST',request.body, modelStep ? 120000 : 15000); }
    catch (error) {
      if (error.httpStatus && error.httpStatus < 500) {
        pending = null;
        // Конфликт версии требует нового снимка и нового решения пользователя.
        if (error.httpStatus === 409) await selectTask(request.taskId, ownerDecision ? undefined : request.runId);
      } else {
        throw new Error(tr('Результат запроса неизвестен. Повторите тот же запрос кнопкой «Повторить запрос».'));
      }
      throw error;
    }
  }
  const response = request.response;
  try {
    tasks = await api('/tasks');
    // Replay может вернуть старую версию: всегда перечитываем актуальный снимок.
    // Another tab may already have created a newer plan. Owner decisions always
    // return to the latest plan, while the original response remains proof of
    // the committed action and is never used to start a different plan.
    await selectTask(request.taskId, ownerDecision ? undefined : response.run_id);
    if (request.reviseAfterReject && (!hermesCapabilities || operationError)) {
      throw new Error('revision synchronization incomplete');
    }
    el('projectSelect').value = task.project_id;
    renderTasks();
  } catch (_) {
    throw new Error(autoCopy(
      'Запрос сохранён на сервере. Состояние не обновилось. Повторите синхронизацию без повторной отправки.',
      'Request saved on the server. State refresh failed. Retry sync without resending.'));
  }
  pending = null;
  // The same explicitly requested rejection is replayable with its original key.
  // Only continue from the exact committed, newest snapshot; never revive a
  // superseded plan or start another revision if someone already created one.
  if (request.reviseAfterReject && run?.run_id === request.runId &&
      run.version === response.version && runs[0]?.run_id === run.run_id &&
      needsOwnerRevision(run) && modelPlanning() &&
      hermesCapabilities?.free_auto_planning_version === 1 && !unsettled()) {
    try { await runAutoPlan(); }
    catch (error) { throw new Error(autoCopy('Отказ сохранён. Доработка остановлена: ', 'Rejection saved. Revision stopped: ') + error.message); }
  }
}
function mutate(path, body, reviseAfterReject = false) {
  if (pending) throw new Error(tr('Завершите предыдущий запрос.'));
  if (isHermes()) {
    const commands = path === `${flowRoot()}/runs/${run?.run_id}/commands`;
    const cancel = commands && body.action === 'cancel';
    const create = path === `${flowRoot()}/tasks/${task?.id}/runs` && modelPlanning() && (!unsettled() || ['cancelled','done'].includes(run?.status));
    const step = commands && ['start','resume','step','block'].includes(body.action) && modelPlanning() && !unsettled();
    const decision = path === `${flowRoot()}/runs/${run?.run_id}/owner-decision` && ['approve','reject'].includes(body.decision) && ownerPlanning() && currentPlan() && !unsettled();
    if (!(cancel || create || step || decision)) throw new Error(tr('Управление Hermes не подтверждено.'));
  }
  pending = {path, body:{...body,idempotency_key:crypto.randomUUID()},taskId:task.id,runId:run?.run_id,reviseAfterReject};
  return sendPending();
}
el('projectForm').onsubmit = event => { event.preventDefault(); action(async () => {
  const project = await api('/projects','POST',{name:el('projectName').value});
  projects.push(project); renderProjects(project.id); el('projectName').value = ''; task = run = null; runs = []; operations = []; operationError = false; renderDetail();
}, true); };
el('flowMode').onchange = () => action(async () => {
  mode = el('flowMode').value; hermesCapabilities = null; hermesHistoryReady = false; el('includeArchitect').checked = false; el('commentText').value = ''; run = null; runs = []; operations = []; operationError = false; renderDetail();
  if (task) await selectTask(task.id);
});
el('projectSelect').onchange = () => { task = run = null; runs = []; operations = []; operationError = false; renderDetail(); };
el('runSelect').onchange = () => action(() => selectTask(task.id,Number(el('runSelect').value)));
el('taskForm').onsubmit = event => { event.preventDefault(); action(async () => {
  task = await api('/tasks','POST',{description:el('taskText').value,project_id:Number(el('projectSelect').value)});
  el('taskText').value = ''; run = null; runs = []; await refreshTasks();
}, true); };
el('newRun').onclick = () => action(() => mutate(`${flowRoot()}/tasks/${task.id}/runs`, {max_steps:Number(el('maxSteps').value),...(isHermes() ? {include_architect:el('includeArchitect').checked} : {})}), true);
el('includeArchitect').onchange = () => { if (el('includeArchitect').checked && Number(el('maxSteps').value) < 4) el('maxSteps').value = '4'; };
function command(actionName) {
  return mutate(`${flowRoot()}/runs/${run.run_id}/commands`, {action:actionName,expected_version:run.version,reason:el('commentText').value});
}
function autoCopy(ru, en) { return panelLocale.language === 'en' ? en : ru; }
function autoNotice(text) {
  el('autoPlanStatus').hidden = false;
  el('autoPlanStatus').textContent = text;
}
function stopAutoPlan() {
  if (autoPlan) { autoPlan.stopped = true; controls(); }
}
window.addEventListener('pagehide', stopAutoPlan);
el('stopAutoPlan').onclick = () => {
  stopAutoPlan();
  autoNotice(autoCopy('Следующий шаг не будет отправлен. Уже отправленный шаг может завершиться.',
                       'No new step will be sent. An in-flight step can still finish.'));
};
async function runAutoPlan() {
  if (!isHermes() || !modelPlanning() || hermesCapabilities?.free_auto_planning_version !== 1 ||
      !run || !currentPlan() || unsettled() || (!needsRevision(run) && !needsOwnerRevision(run) && !['planned','running'].includes(run.status))) return;
  const fix = needsRevision(run) || needsOwnerRevision(run) || el('autoRevision').checked;
  el('autoRevision').checked = false;
  const job = {stopped:false, taskId:task.id, runId:run.run_id};
  autoPlan = job;
  controls();
  const root = `/taskflow/v2/runs/${job.runId}`;
  const deadline = Date.now() + 5 * 60 * 1000;
  const limit = Math.min(4, run.max_steps - run.steps_done);
  let snapshot = run;
  async function send(command) {
    if (job.stopped || Date.now() >= deadline) return null;
    return api(`${root}/auto-command`,'POST',
      {action:command,expected_version:snapshot.version,idempotency_key:crypto.randomUUID()}, Math.min(120000, deadline - Date.now()));
  }
  try {
    autoNotice(autoCopy('Автоплан запущен. Страницу нужно оставить открытой.',
                        'Auto-plan started. Keep this page open.'));
    if (snapshot.status === 'planned') snapshot = await send('start') || snapshot;
    for (let count = 0; count < limit && snapshot.status === 'running'; count++) {
      const response = await send('step');
      if (!response || job.stopped) break;
      if (response.steps_done !== snapshot.steps_done + 1)
        throw new Error(autoCopy('Шаг не завершён. Автоплан остановлен без повтора.',
                                 'Step did not complete. Auto-plan stopped without retrying.'));
      // Never continue from a replayed or externally advanced snapshot.
      const [latest, history] = await Promise.all([api(root), api(`${root}/operations`)]);
      if (latest.version !== response.version || history.some(op => ['running','result_ready','unknown'].includes(op.state))) {
        throw new Error(autoCopy('Состояние изменилось или исход неизвестен. Автоплан остановлен.',
                                 'State changed or an outcome is unknown. Auto-plan stopped.'));
      }
      snapshot = latest;
      autoNotice(autoCopy(`Шагов: ${snapshot.steps_done}/${snapshot.max_steps}.`,
                          `Steps: ${snapshot.steps_done}/${snapshot.max_steps}.`));
    }
    if (fix && (needsRevision(snapshot) || needsOwnerRevision(snapshot)) && !job.stopped) {
      snapshot = await reviseUntilReviewed(snapshot,job,api,(n,r) =>
        autoNotice(autoCopy(`Исправление ${n}/3. Процесс №${r.run_id}, шагов ${r.steps_done}/3`,
                            `Revision ${n}/3. Run #${r.run_id}, steps ${r.steps_done}/3`)));
    }
    if (!job.stopped) autoNotice(needsRevision(snapshot)
      ? autoCopy('Ревьюер запросил исправления. Проверьте замечания.', 'Reviewer requested changes. Check findings.')
      : snapshot.status === 'awaiting_owner' && snapshot.artifacts.at(-1)?.content?.verdict==='approve'
      ? autoCopy('Ревьюер одобрил план. Решение владельца ожидается.', 'Reviewer approved. Owner decision pending.')
      : autoCopy('Автоплан остановлен. Проверь состояние процесса.', 'Auto-plan stopped. Check the run state.'));
  } catch (error) {
    autoNotice(autoCopy('Автоплан остановлен. Автоповтора нет; проверь историю перед новым запуском.',
                        'Auto-plan stopped. No automatic retry; check the history before restarting.'));
    throw error;
  } finally {
    try { await selectTask(job.taskId, job.runId); }
    catch (_) { autoNotice(autoCopy('Обновите состояние процесса.', 'Refresh the run status.')); }
    finally { autoPlan = null; }
    controls();
  }
}
el('autoPlan').onclick = () => action(runAutoPlan);
el('ownerRejectReason').oninput = controls;
el('runTask').onclick = () => action(() => command(run.status === 'planned' ? 'start' : 'resume'), true);
el('stepTask').onclick = () => action(() => command('step'), true);
el('pauseTask').onclick = () => action(() => command('block'), true);
el('stopTask').onclick = () => action(() => command('cancel'), true);
for (const [id, decision] of [['approveTask','approve'],['rejectTask','reject']]) {
  el(id).onclick = () => action(async () => {
    const revision = decision === 'reject' && ownerRevisionSupported();
    const reason = revision ? el('ownerRejectReason').value.trim() : el('commentText').value;
    if (revision && !reason) return;
    await mutate(`${flowRoot()}/runs/${run.run_id}/owner-decision`, {decision, expected_version:run.version, reason}, revision);
  }, true);
}
el('retryRequest').onclick = () => action(sendPending, true);
el('refreshTasks').onclick = () => action(refreshTasks);
el('refreshModels').onclick = () => action(refreshModels);
async function init() {
  try { projects = await api('/projects'); renderProjects(); await refreshTasks(); await refreshModels(); status('Подключено'); }
  catch (error) { status(error.message, 'error'); }
  controls(); renderDirector();
}
el('languageSelect').onchange = () => panelLocale.setLanguage(el('languageSelect').value);
document.addEventListener('panel-language-change', () => {
  renderDetail();
});
panelLocale.apply();
init();
