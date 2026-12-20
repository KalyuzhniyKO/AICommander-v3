(() => {
  const panel = el('inventoryPilot'), refresh = el('inventoryRefresh');
  const next = el('inventoryNext'), evidence = el('inventoryEvidence');
  const label = (ru, en) => panelLocale.language === 'en' ? en : ru;
  let epoch = 0;
  function reset() {
    epoch++;
    panel.hidden = !(isHermes() && run && ['awaiting_owner', 'done'].includes(run.status));
    el('inventoryTitle').textContent = label('Тестовый проект · Приёмка товара', 'Test project · Inventory receipt');
    refresh.textContent = label('Проверить этап и QA', 'Check stage and QA');
    refresh.disabled = false;
    next.hidden = true;
    evidence.textContent = '';
  }
  async function execute(action, expected = '') {
    const token = ++epoch, id = run.run_id;
    next.hidden = true;
    refresh.disabled = true;
    evidence.textContent = label('Выполняется…', 'Working…');
    try {
      const data = await api('/taskflow/v2/runs/' + id + '/inventory', 'POST', {action, expected}, 200000);
      if (token !== epoch || run?.run_id !== id) return;
      if (action === 'qa') {
        await selectTask(task.id, id);
        if (run?.run_id === id && isHermes()) await execute('status');
        return;
      }
      const actions = {
        plan: ['propose', String(data.version), label('Запросить предложение Codex по подписке', 'Request Codex subscription proposal')],
        proposal: ['qa', data.approval, label('Одобрить план и правку, запустить QA', 'Approve plan and edit, run QA')],
        reviewed: ['draft', data.manifest, label('Опубликовать Draft PR и проверить CI', 'Publish Draft PR and check CI')],
        draft: ['ci', '', label('Обновить CI', 'Refresh CI')]
      };
      const messages = {
        disabled: label('Пилот отключён', 'Pilot disabled'),
        review: label('Нужна независимая подпись проверки diff', 'Independent diff review signature required'),
        interrupted: label('Прервано. Повтор заблокирован', 'Interrupted. Retry blocked'),
        qa_failed: label('QA не пройден', 'QA failed')
      };
      const {diff, ...details} = data;
      evidence.textContent = [messages[data.stage], diff, JSON.stringify(details, null, 2)].filter(Boolean).join('\n');
      const step = actions[data.stage];
      if (step) {
        next.textContent = step[2];
        next.hidden = false;
        next.onclick = () => execute(step[0], step[1]);
      }
    } catch {
      if (token === epoch) evidence.textContent = label('Действие заблокировано или ответ не получен. Проверьте этап.', 'Blocked or no response. Check stage.');
    } finally {
      if (token === epoch) refresh.disabled = false;
    }
  }
  refresh.onclick = () => execute('status');
  document.addEventListener('panel-task-change', reset);
  document.addEventListener('panel-language-change', reset);
  reset();
})();
