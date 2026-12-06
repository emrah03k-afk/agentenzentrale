let editorMayClose = null;

async function editAgent(aid) {
  try {
    const latest = await call('agents');
    S.agents = latest.agents;
    const a = agent(aid);
    if (!a) throw new Error('Agent nicht gefunden. Bitte aktualisieren.');
    modal(`<div class="eyebrow">${esc(a.name)}</div><h2>Regeln bearbeiten</h2>
      <p>Bestimme, wofür dieser Agent zuständig ist und wie er arbeiten soll.</p>
      <form id="editAgentForm">
        <label for="editDescription">Zuständigkeit</label>
        <textarea id="editDescription" required minlength="5" maxlength="1000" style="min-height:75px"></textarea>
        <label for="editRules">Arbeitsregeln</label>
        <textarea id="editRules" required minlength="10" maxlength="100000" style="min-height:260px" spellcheck="false"></textarea>
        <p>Gilt für neue Aufträge in dieser App. Bereits laufende Chats übernehmen Änderungen nicht automatisch; andere Codex-Sitzungen gegebenenfalls neu starten. Die bisherige Fassung wird beim Speichern gesichert.</p>
        ${a.readOnly?'<p><strong>Dieser Agent hat weiterhin nur Lesezugriff.</strong></p>':''}
        <div id="editState" class="smallnote" role="status">Keine ungespeicherten Änderungen</div>
        <div class="formerror" id="editError" role="alert"></div>
        <div id="discardPrompt" class="notice hidden" role="alert">Dein Entwurf ist noch nicht gespeichert.
          <div style="display:flex;gap:10px;margin-top:12px"><button type="button" class="secondary" id="keepEditing">Weiter bearbeiten</button><button type="button" class="secondary" id="discardEditing">Änderungen verwerfen</button></div>
        </div>
        <footer><button type="button" class="secondary" data-close>Abbrechen</button><button type="submit" class="primary" id="editSave">Regeln speichern</button></footer>
      </form>`);
    $('#modal').dataset.kind = 'edit';
    $('#modal .modal').style.width = '780px';
    $('#editDescription').value = a.description;
    $('#editRules').value = a.instructions;
    const dirty = () => $('#editDescription').value !== a.description || $('#editRules').value !== a.instructions;
    const update = () => {
      $('#editState').textContent = dirty() ? 'Ungespeicherte Änderungen' : 'Keine ungespeicherten Änderungen';
      $('#discardPrompt').classList.add('hidden');
    };
    $('#editDescription').oninput = update;
    $('#editRules').oninput = update;
    editorMayClose = () => {
      if (!dirty()) return true;
      $('#discardPrompt').classList.remove('hidden');
      $('#keepEditing').focus();
      return false;
    };
    $('#keepEditing').onclick = () => { $('#discardPrompt').classList.add('hidden'); $('#editRules').focus(); };
    $('#discardEditing').onclick = () => { editorMayClose = null; closeModal(); showApproval(); };
    $('#editAgentForm').onsubmit = async e => {
      e.preventDefault();
      $('#editSave').disabled = true;
      $('#editSave').textContent = 'Wird gespeichert …';
      $('#editError').textContent = '';
      $('#modal').dataset.locked = 'true';
      try {
        const r = await call('updateAgent', {agentId: a.id, version: a.version,
          description: $('#editDescription').value, instructions: $('#editRules').value});
        S.agents = S.agents.map(item => item.id === r.agent.id ? r.agent : item);
        $('#modal').dataset.locked = 'false';
        editorMayClose = null;
        closeModal();
        if (S.view === 'agent' || S.view === 'team' || S.view === 'home') render();
        toast(r.changed ? 'Regeln gespeichert. Die bisherige Fassung ist gesichert.' : 'Regeln sind bereits auf diesem Stand gespeichert.');
        showApproval();
      } catch (err) {
        $('#modal').dataset.locked = 'false';
        $('#editError').textContent = err.message;
        $('#editSave').disabled = false;
        $('#editSave').textContent = 'Regeln speichern';
      }
    };
  } catch (err) { notice(err.message); }
}
