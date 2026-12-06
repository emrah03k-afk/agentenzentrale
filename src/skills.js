const skillState = {items: [], errors: [], query: '', selected: null, token: 0};

function agentSkillEntries(links=[]){
  const entries=[],byId=new Map();
  for(const link of links){
    const existing=link.id&&byId.get(link.id);
    if(existing){if(link.kind&&!existing.kinds.includes(link.kind))existing.kinds.push(link.kind);continue}
    const entry={...link,kinds:link.kind?[link.kind]:[]};entries.push(entry);
    if(link.id)byId.set(link.id,entry);
  }
  return entries;
}

function mountAgentSkills(aid){
  const a=agent(aid),info=a?.skillLinks||{links:[]},entries=agentSkillEntries(info.links);
  const section=document.createElement('section');section.className='agent-skills';
  section.setAttribute('aria-label',`Skills für ${a?.name||'diese Rolle'}`);
  const cards=entries.map((x,i)=>{
    const name=x.displayName||x.name,kind=x.kinds.map(k=>k==='manual'?'in Arbeitsregeln':'zugeordnet').join(' · ');
    if(!x.id)return `<div class="skill-link-missing"><strong>${esc(name)}</strong><span>${x.status==='ambiguous'?'Nicht eindeutig':'Nicht im aktiven Katalog'}${kind?' · '+esc(kind):''}</span></div>`;
    return `<button class="agent-skill-card" data-skill="${esc(x.id)}" aria-label="${esc(name)} – Skill öffnen" aria-describedby="agentSkillDescription${i}"><span class="agent-skill-title"><strong>${esc(name)}</strong><span aria-hidden="true">↗</span></span><span class="agent-skill-description" id="agentSkillDescription${i}">${esc(x.description||'Keine Kurzbeschreibung hinterlegt.')}</span><small class="agent-skill-meta">${kind?esc(kind)+' · ':''}${esc(x.origin||'Herkunft nicht angegeben')}</small></button>`;
  }).join('');
  section.innerHTML=`<div class="sectionhead"><div class="agent-skills-heading"><h2>Verknüpfte Skills</h2><span class="agent-skill-count">${entries.length} ${entries.length===1?'Skill':'Skills'}</span></div><button class="secondary" data-manage-skills="${esc(aid)}">Skills zuordnen</button></div>
    ${info.error?`<p class="notice">${esc(info.error)}</p>`:''}
    ${entries.length?`<div class="agent-skill-grid">${cards}</div>`:'<p class="smallnote">Für diese Rolle sind noch keine Skills verknüpft.</p>'}
    <p class="smallnote">Für passende Aufträge hinterlegt. Ein Klick öffnet die vollständige Anleitung.</p>`;
  const mount=$('#agentSkillsMount');if(mount)mount.replaceChildren(section);else $('#rules')?.after(section);
}

async function editAgentSkills(aid){
  try{
    const [ar,sr]=await Promise.all([call('agents'),call('skills')]);S.agents=ar.agents;
    const a=agent(aid);if(!a)throw Error('Agent nicht gefunden.');
    const info=a.skillLinks||{links:[],managedReferences:[]};
    if(info.error)throw Error(info.error);
    const key=r=>JSON.stringify({source:r.source,name:r.name});
    const selected=new Set((info.managedReferences||[]).map(key)),groups=new Map();
    for(const item of sr.skills||[]){if(!item.reference)continue;const k=key(item.reference);if(!groups.has(k))groups.set(k,[]);groups.get(k).push(item)}
    const rows=[...groups].map(([k,items])=>({key:k,reference:items[0].reference,name:items[0].displayName||items[0].name,origin:items[0].origin,ambiguous:items.length!==1}));
    for(const ref of info.managedReferences||[]){const k=key(ref);if(!groups.has(k))rows.push({key:k,reference:ref,name:ref.name,origin:ref.source,missing:true})}
    rows.sort((a,b)=>a.name.localeCompare(b.name,'de'));
    modal(`<div class="eyebrow">${esc(a.name)}</div><h2>Skills zuordnen</h2><p>Wähle Anleitungen für passende Aufträge. Bestehende manuelle Verweise werden dadurch nicht überschrieben.</p>
      <form id="agentSkillsForm"><input class="search" id="agentSkillSearch" type="search" placeholder="Skill suchen …" aria-label="Skill für Agent suchen">
      <div class="skill-choice-list">${rows.map(r=>`<label class="skill-choice" data-skill-choice><input type="checkbox" value="${esc(r.key)}" ${selected.has(r.key)?'checked':''} ${r.ambiguous&&!selected.has(r.key)?'disabled':''}><span><strong>${esc(r.name)}</strong><small>${esc(r.origin)}${r.ambiguous?' · nicht eindeutig':r.missing?' · nicht verfügbar, zum Entfernen abwählen':''}</small></span></label>`).join('')}</div>
      ${info.links.some(x=>x.kind==='manual')?`<p class="smallnote"><strong>In Arbeitsregeln genannt:</strong> ${info.links.filter(x=>x.kind==='manual').map(x=>esc(x.displayName||x.name)).join(', ')}. Diese Verweise bleiben beim Abwählen erhalten; ändere sie bei Bedarf unter «Regeln bearbeiten».</p>`:''}
      <p class="smallnote">Gilt für neue Aufträge. Laufende Chats übernehmen die Änderung nicht automatisch. Die bisherige Rollenfassung wird gesichert.</p>
      <div class="formerror" id="agentSkillsError" role="alert"></div><div class="notice hidden" id="agentSkillsDiscard">Deine Auswahl ist noch nicht gespeichert.<div class="detailtools"><button type="button" class="secondary" id="agentSkillsKeep">Weiter bearbeiten</button><button type="button" class="secondary" id="agentSkillsForget">Änderungen verwerfen</button></div></div>
      <footer><button type="button" class="secondary" data-close>Abbrechen</button><button class="primary" id="agentSkillsSave">Zuordnung speichern</button></footer></form>`);
    $('#modal').dataset.kind='agent-skills';$('#modal .modal').style.width='780px';
    const inputs=()=>[...$('#agentSkillsForm').querySelectorAll('input[type="checkbox"]')];
    const current=()=>new Set(inputs().filter(i=>i.checked).map(i=>i.value));
    const dirty=()=>{const values=current();return values.size!==selected.size||[...values].some(k=>!selected.has(k))};
    editorMayClose=()=>{if(!dirty())return true;$('#agentSkillsDiscard').classList.remove('hidden');return false};
    $('#agentSkillsKeep').onclick=()=>$('#agentSkillsDiscard').classList.add('hidden');
    $('#agentSkillsForget').onclick=()=>{editorMayClose=null;closeModal();showApproval()};
    $('#agentSkillSearch').oninput=e=>{const q=e.target.value.toLocaleLowerCase();$('#agentSkillsForm').querySelectorAll('[data-skill-choice]').forEach(row=>row.hidden=!row.textContent.toLocaleLowerCase().includes(q))};
    $('#agentSkillsForm').onsubmit=async e=>{e.preventDefault();$('#agentSkillsSave').disabled=true;$('#modal').dataset.locked='true';$('#agentSkillsError').textContent='';try{
      await call('updateAgentSkills',{agentId:aid,version:a.version,references:[...current()].map(k=>JSON.parse(k))});
      const refreshed=await call('agents');S.agents=refreshed.agents;editorMayClose=null;$('#modal').dataset.locked='false';closeModal();render();toast('Skill-Zuordnung gespeichert. Gilt für neue passende Aufträge.');showApproval();
    }catch(err){$('#modal').dataset.locked='false';$('#agentSkillsSave').disabled=false;$('#agentSkillsError').textContent=err.message}};
  }catch(err){notice(err.message)}
}

function createSkill(){
  modal(`<div class="eyebrow">Eigene Anleitung</div><h2>Skill erstellen</h2><p>Speichere einen wiederverwendbaren Ablauf. Das Erstellen führt ihn noch nicht aus.</p><form id="createSkillForm">
    <label for="newSkillName">Name (z.B. angebote-pruefen)</label><input id="newSkillName" required maxlength="63" pattern="[a-z][a-z0-9]*(-[a-z0-9]+)*" placeholder="angebote-pruefen">
    <label for="newSkillDescription">Wann soll der Skill genutzt werden?</label><textarea id="newSkillDescription" required minlength="5" maxlength="4000" style="min-height:80px" placeholder="Beschreibe kurz den Zweck und passende Aufträge."></textarea>
    <label for="newSkillBody">Anleitung</label><textarea id="newSkillBody" required minlength="10" maxlength="200000" style="min-height:220px" placeholder="Ziel, wichtige Schritte und Grenzen. Nur Hinweise, die für diesen Ablauf wirklich nötig sind."></textarea>
    <p class="smallnote">Der neue Skill wird persönlich gespeichert. Er ersetzt keine vorhandene Anleitung und verbindet keine Konten. Du kannst ihn danach einem Agenten zuordnen.</p>
    <div id="newSkillError" class="formerror" role="alert"></div><div class="notice hidden" id="newSkillDiscard">Dein Skill ist noch nicht gespeichert.<div class="detailtools"><button type="button" class="secondary" id="newSkillKeep">Weiter bearbeiten</button><button type="button" class="secondary" id="newSkillForget">Entwurf verwerfen</button></div></div>
    <footer><button type="button" class="secondary" data-close>Abbrechen</button><button class="primary" id="newSkillSave">Skill erstellen</button></footer></form>`);
  $('#modal').dataset.kind='skill-create';$('#modal .modal').style.width='800px';
  editorMayClose=()=>{if(!['newSkillName','newSkillDescription','newSkillBody'].some(id=>$('#'+id).value))return true;$('#newSkillDiscard').classList.remove('hidden');return false};
  $('#newSkillKeep').onclick=()=>$('#newSkillDiscard').classList.add('hidden');$('#newSkillForget').onclick=()=>{editorMayClose=null;closeModal();showApproval()};
  $('#createSkillForm').onsubmit=async e=>{e.preventDefault();$('#newSkillSave').disabled=true;$('#modal').dataset.locked='true';$('#newSkillError').textContent='';try{
    const r=await call('createSkill',{name:$('#newSkillName').value,description:$('#newSkillDescription').value,body:$('#newSkillBody').value});
    editorMayClose=null;$('#modal').dataset.locked='false';closeModal();await openSkill(r.skill.id);toast('Persönlicher Skill erstellt. Er wurde noch nicht ausgeführt.');showApproval();
  }catch(err){$('#modal').dataset.locked='false';$('#newSkillSave').disabled=false;$('#newSkillError').textContent=err.message}};
}

async function renderSkills() {
  const token = ++skillState.token;
  $('#content').innerHTML = '<h1>Skills</h1><p class="intro">Deine wiederverwendbaren Anleitungen werden geladen …</p>';
  try {
    const result = await call('skills');
    if (S.view !== 'skills' || token !== skillState.token) return;
    skillState.items = result.skills;
    skillState.errors = result.errors || [];
    $('#content').innerHTML = `<div class="eyebrow">Wissen für dein Team</div><div class="sectionhead"><h1>Skills</h1><button class="primary" data-create-skill="1">＋ Skill erstellen</button></div>
      <p class="intro">Skills geben deinen Agenten Anleitungen und Fachwissen für wiederkehrende Aufgaben.</p>
      <div class="controls"><input id="skillSearch" class="search" type="search" aria-label="Skills suchen" placeholder="Skill oder Thema suchen …" value="${esc(skillState.query)}"></div>
      <p class="smallnote skill-hint">Eigene Skills kannst du hier bearbeiten. Mitgelieferte Skills kannst du ansehen; sie werden über ihre Erweiterung aktualisiert.</p>
      <div id="skillErrors"></div><div id="skillResults"></div>`;
    if (skillState.errors.length) {
      const n = document.createElement('div');
      n.className = 'notice';
      n.textContent = 'Einige Skills konnten nicht geladen werden: ' + skillState.errors.join('\n');
      $('#skillErrors').appendChild(n);
    }
    $('#skillSearch').oninput = e => { skillState.query = e.target.value; renderSkillResults(); };
    renderSkillResults();
  } catch (err) {
    if (S.view !== 'skills' || token !== skillState.token) return;
    $('#content').innerHTML = `<h1>Skills</h1><div class="notice" role="alert">${esc(err.message)}</div><button class="secondary" data-view="skills">Erneut laden</button>`;
  }
}

function renderSkillResults() {
  const q = skillState.query.trim().toLocaleLowerCase();
  const visible = skillState.items.filter(x => [x.name, x.displayName, x.description, x.origin].join(' ').toLocaleLowerCase().includes(q)).sort((a, b) => Number(b.editable) - Number(a.editable) || (a.displayName || a.name).localeCompare(b.displayName || b.name, 'de'));
  $('#skillResults').innerHTML = `<div class="sectionhead"><h2>${q ? 'Suchergebnisse' : 'Verfügbare Skills'}</h2><span>${visible.length} ${visible.length === 1 ? 'Skill' : 'Skills'}</span></div>` +
    (visible.length ? `<div class="skill-grid">${visible.map(x => `<button class="skill-card" data-skill="${esc(x.id)}">
      <span class="skill-card-top"><span class="skill-icon" aria-hidden="true">◇</span><span class="badge ${x.editable ? 'live' : ''}">${x.editable ? 'Bearbeitbar' : 'Nur ansehen'}</span></span>
      <h3>${esc(x.displayName || x.name)}</h3><p>${esc(x.description)}</p>
      <span class="skill-card-foot"><span>${esc(x.origin)}</span><span class="arrow" aria-hidden="true">↗</span></span></button>`).join('')}</div>` :
      `<div class="list empty">${q ? 'Keine Skills zu dieser Suche gefunden.' : 'Hier sind noch keine Skills eingerichtet.'}</div>`);
}

async function openSkill(id) {
  const token = ++skillState.token;
  skillState.selected = null;
  S.view = 'skill';
  render();
  window.scrollTo(0, 0);
  try {
    const r = await call('readSkill', {id});
    if (S.view !== 'skill' || token !== skillState.token) return;
    skillState.selected = r.skill;
    render();
  } catch (err) {
    if (S.view !== 'skill' || token !== skillState.token) return;
    $('#content').innerHTML = `<button class="back" data-view="skills">← Alle Skills</button><h1>Skill konnte nicht geladen werden</h1><div class="notice" role="alert">${esc(err.message)}</div>`;
  }
}

function renderSkillDetail() {
  const x = skillState.selected;
  if (!x) { $('#content').innerHTML = '<p class="intro">Skill wird geladen …</p>'; return; }
  $('#content').innerHTML = `<button class="back" data-view="skills">← Alle Skills</button>
    <div class="eyebrow">${esc(x.origin)}</div><h1 class="skill-title">${esc(x.displayName || x.name)}</h1>
    <p class="intro skill-description">${esc(x.description)}</p>
    <div class="detailtools">${x.editable ? `<button class="primary" data-edit-skill="${esc(x.id)}">Skill bearbeiten</button>` : '<span class="badge">Mitgelieferter Skill · Nur ansehen</span>'}</div>
    ${!x.editable && x.readOnlyReason ? `<p class="smallnote skill-hint">${esc(x.readOnlyReason)}</p>` : ''}
    <section class="skill-agent-links"><div class="sectionhead"><h2>Mit Agenten verknüpft</h2></div>${(x.agents||[]).length?`<div class="skill-chips">${x.agents.map(a=>`<button class="secondary" data-agent="${esc(a.id)}">${esc(agent(a.id)?.name||a.name)} · ${a.kinds?.includes('manual')?'in Arbeitsregeln':'zugeordnet'}</button>`).join('')}</div>`:'<p class="smallnote">In keiner persönlichen Rolle ausdrücklich verknüpft. Der Skill kann bei passenden Aufträgen dennoch ausgewählt werden.</p>'}<p class="smallnote">Ein Verweis ist keine Ausführung und verbindet keine zusätzlichen Konten oder Werkzeuge.</p></section><div class="sectionhead"><h2>Anleitung</h2></div><div class="rules skill-body">${esc(x.body)}</div>`;
}

async function editSkill(id) {
  try {
    const {skill: x} = await call('readSkill', {id});
    if (!x.editable) { toast(x.readOnlyReason || 'Dieser mitgelieferte Skill kann hier nur angesehen werden.'); return; }
    modal(`<div class="eyebrow">Eigener Skill</div><h2>Skill bearbeiten</h2><p>${esc(x.displayName || x.name)}</p>
      <form id="editSkillForm"><label for="skillDescription">Kurzbeschreibung</label>
      <textarea id="skillDescription" required maxlength="4000" style="min-height:85px"></textarea>
      <label for="skillBody">Anleitung</label><textarea id="skillBody" required maxlength="200000" style="min-height:290px" spellcheck="false"></textarea>
      <p>Die Beschreibung erklärt, wann der Skill verwendet werden soll. Die Anleitung bestimmt, wie die Agents damit arbeiten. Die bisherige Fassung wird beim Speichern gesichert. Bereits laufende Chats übernehmen Änderungen möglicherweise erst beim nächsten Laden.</p>
      <div id="skillEditState" class="smallnote" role="status">Keine ungespeicherten Änderungen</div>
      <div class="formerror" id="skillEditError" role="alert"></div>
      <div id="skillDiscardPrompt" class="notice hidden" role="alert">Dein Entwurf ist noch nicht gespeichert.
        <div style="display:flex;gap:10px;margin-top:12px"><button type="button" class="secondary" id="skillKeepEditing">Weiter bearbeiten</button><button type="button" class="secondary" id="skillDiscardEditing">Änderungen verwerfen</button></div>
      </div><footer><button type="button" class="secondary" data-close>Abbrechen</button><button type="submit" class="primary" id="skillSave">Skill speichern</button></footer></form>`);
    $('#modal').dataset.kind = 'skill-edit';
    $('#modal .modal').style.width = '820px';
    $('#skillDescription').value = x.description;
    $('#skillBody').value = x.body;
    const dirty = () => $('#skillDescription').value !== x.description || $('#skillBody').value !== x.body;
    const update = () => {
      $('#skillEditState').textContent = dirty() ? 'Ungespeicherte Änderungen' : 'Keine ungespeicherten Änderungen';
      $('#skillDiscardPrompt').classList.add('hidden');
    };
    $('#skillDescription').oninput = update;
    $('#skillBody').oninput = update;
    editorMayClose = () => {
      if (!dirty()) return true;
      $('#skillDiscardPrompt').classList.remove('hidden');
      $('#skillKeepEditing').focus();
      return false;
    };
    $('#skillKeepEditing').onclick = () => { $('#skillDiscardPrompt').classList.add('hidden'); $('#skillBody').focus(); };
    $('#skillDiscardEditing').onclick = () => { editorMayClose = null; closeModal(); showApproval(); };
    $('#editSkillForm').onsubmit = async e => {
      e.preventDefault();
      const description = $('#skillDescription').value, body = $('#skillBody').value;
      $('#skillSave').disabled = true;
      $('#skillSave').textContent = 'Wird gespeichert …';
      $('#skillEditError').textContent = '';
      $('#modal').dataset.locked = 'true';
      $('#skillDescription').disabled = true;
      $('#skillBody').disabled = true;
      try {
        const r = await call('updateSkill', {id: x.id, version: x.version, description, body});
        skillState.selected = r.skill;
        skillState.items = skillState.items.map(v => v.id === r.skill.id ? {...v, ...r.skill} : v);
        $('#modal').dataset.locked = 'false';
        editorMayClose = null;
        closeModal();
        if (S.view === 'skill') render();
        toast(r.changed === false ? 'Der Skill ist bereits auf diesem Stand gespeichert.' : 'Skill gespeichert. Die bisherige Fassung ist gesichert.');
        showApproval();
      } catch (err) {
        $('#modal').dataset.locked = 'false';
        $('#skillEditError').textContent = err.message;
        $('#skillSave').disabled = false;
        $('#skillSave').textContent = 'Skill speichern';
        $('#skillDescription').disabled = false;
        $('#skillBody').disabled = false;
      }
    };
  } catch (err) { notice(err.message); }
}

document.addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.createSkill) createSkill();
  else if (b.dataset.manageSkills) editAgentSkills(b.dataset.manageSkills);
  else if (b.dataset.skill) openSkill(b.dataset.skill);
  else if (b.dataset.editSkill) editSkill(b.dataset.editSkill);
});
