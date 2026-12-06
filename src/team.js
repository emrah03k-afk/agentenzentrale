// Organisation metadata comes from the same local source used by the agents.
// Robot colours and emblems describe functions, never tools or permissions.
const teamPalette=['#78d7ff','#e9c17b','#bca7f5','#efa58f','#8ed9bc','#b6c6e6'];
let teamRoot='roles',teamQuery='',teamObserver=null,teamRenderKey='';
const emblemPaths={
 coordination:'<rect x="17" y="17" width="11" height="11" rx="3"/><rect x="36" y="17" width="11" height="11" rx="3"/><rect x="26.5" y="37" width="11" height="11" rx="3"/><path d="M22.5 28v5h19v-5M32 33v4"/>',
 project:'<rect x="15" y="17" width="35" height="33" rx="5"/><path d="M23 13v8M42 13v8M15 27h35M22 36h8M22 43h17"/>',
 quality:'<path d="M32 11l18 7v13c0 11-8 18-18 23-10-5-18-12-18-23V18zM23 31l6 6 13-14"/>',
 generic:'<path d="M32 13l19 19-19 19-19-19z"/><circle cx="32" cy="32" r="7"/>'
};
function teamDataKey(){const structure=S.threads.map(t=>[t.id,t.name,t.agentId,t.parentId,t.rootId,t.rootName,t.child,t.automatic,t.agentRole,t.nickname,t.taskLabel,t.lineage]).sort((a,b)=>a[0].localeCompare(b[0]));return JSON.stringify([S.agents,S.organisation||null,structure,S.archived,[...S.running].sort()])}
function personHash(key){let n=0;for(const c of String(key))n=(n*31+c.charCodeAt(0))>>>0;return n}
function personColor(key){
 const org=typeof S==='undefined'?null:S.organisation,nodes=organisationNodes(org),leaders=Array.isArray(org?.leaders)?org.leaders:[];
 if(key===org?.root||key===org?.coordinator)return teamPalette[0];
 if((org?.oversight||[]).includes(key))return '#c7cce5';
 const department=configuredPath(key,nodes).find(id=>leaders.includes(id)),index=leaders.indexOf(department);
 return teamPalette[(index<0?personHash(key):index)%teamPalette.length];
}
function personSVG(key,symbol){
 const kind=roleMetadata(key).kind;
 const emblems={executive:'coordination',coordinator:'coordination',leader:'project',manager:'project',oversight:'quality'};
 const color=personColor(key),path=emblemPaths[symbol||emblems[kind]]||emblemPaths.generic,smiling=personHash(key)%3===0;
 const eyes=smiling?'<path d="M25 34q4-6 8 0M47 34q4-6 8 0" fill="none" stroke-width="3.6"/>':'<rect x="25" y="29" width="8" height="11" rx="4"/><rect x="47" y="29" width="8" height="11" rx="4"/>';
 return `<svg class="person-figure robot-figure" viewBox="0 0 80 80" aria-hidden="true"><g stroke-linecap="round" stroke-linejoin="round"><path d="M40 8v7" stroke="${color}" stroke-width="2.5"/><circle cx="40" cy="7" r="3.5" fill="${color}"/><rect x="6" y="27" width="7" height="18" rx="3.5" fill="${color}99"/><rect x="67" y="27" width="7" height="18" rx="3.5" fill="${color}99"/><rect x="12" y="15" width="56" height="39" rx="14" fill="#243d59" stroke="${color}" stroke-width="1.7"/><path d="M24 19h32" stroke="#eef6ff" stroke-opacity=".22" stroke-width="2"/><rect x="19" y="22" width="42" height="25" rx="9" fill="#0a1728"/><g fill="${color}" stroke="${color}">${eyes}</g><path d="M36 43q4 2 8 0" fill="none" stroke="${color}" stroke-opacity=".7" stroke-width="1.5"/><path d="M32 55v3m16-3v3" stroke="${color}" stroke-width="2"/><rect x="25" y="58" width="30" height="15" rx="6" fill="${color}25" stroke="${color}" stroke-opacity=".8" stroke-width="1.4"/><path d="M20 61l-3 7m43-7 3 7M32 74v3m16-3v3" stroke="${color}" stroke-width="3"/><g transform="translate(33 58) scale(.22)" fill="none" stroke="${color}" stroke-width="5">${path}</g></g></svg>`;
}
function organisationNodes(organisation){return new Map((Array.isArray(organisation?.nodes)?organisation.nodes:[]).filter(n=>n&&typeof n.id==='string').map(n=>[n.id,n]))}
function configuredPath(id,nodes){const path=[],seen=new Set();let n=nodes.get(id);while(n&&!seen.has(n.id)){seen.add(n.id);path.unshift(n.id);n=nodes.get(n.parent)}return path}
function roleMetadata(id){return organisationNodes(typeof S==='undefined'?null:S.organisation).get(id)||{}}
function roleLevel(id){return {executive:'Zentrale Leitung',coordinator:'Ausführungskoordination',leader:'Bereichsleitung',manager:'Teamleitung',specialist:'Fachagent',oversight:'Unabhängige Prüfung'}[roleMetadata(id).kind]||'Fachagent'}
function roleSummary(a){return roleMetadata(a.id).summary||a.description||''}
// Ausbildungsführung is a separate responsibility, never an operational parent.
function learningLeadMetadata(organisation){
 const id=organisation?.learning_lead,n=organisationNodes(organisation).get(id);
 return typeof id==='string'&&/^[A-Za-z][A-Za-z0-9_-]{0,99}$/.test(id)&&n?.kind==='leader'&&Array.isArray(organisation?.leaders)&&organisation.leaders.includes(id)&&id!==organisation.root&&id!==organisation.coordinator&&!(organisation.oversight||[]).includes(id)?n:null;
}
function renderLearningLeadership(){
 const lead=learningLeadMetadata(S.organisation);if(!lead)return '';
 const a=agent(lead.id),link=a?`<button data-agent="${esc(a.id)}" aria-label="${esc(a.name)} – Ausbildungsleitung öffnen">${esc(a.name)}</button>`:'<span class="missing-leader">Ausbildungsleitung nicht geladen</span>';
 return `<section class="org-learning" aria-label="Bereichsübergreifende Ausbildungsführung"><span class="learning-line" aria-hidden="true"></span><p>Ausbildungsführung für alle Rollen: ${link}</p></section>`;
}
function renderLearningRelationship(id){
 const lead=learningLeadMetadata(S.organisation),n=organisationNodes(S.organisation).get(id);if(!lead||!n)return '';
 const a=agent(lead.id),name=a?.name||lead.title,link=a?`<button data-agent="${esc(lead.id)}" aria-label="${esc(name)} – Ausbildungsleitung öffnen">${esc(name)}</button>`:`<span>${esc(name)} (nicht geladen)</span>`;
 let label,scope;
 if(id===lead.id){label='Ausbildungsführung';scope='Führt die Ausbildung aller Fachleiter und Rollen mit Lernzielen, Übungen und Lernberichten. Eigene Leistung wird unabhängig geprüft.'}
 else if(n.kind==='oversight'){label='Lernteilnahme';scope=`Lernziele, Übungen und Lernberichte bei ${link}. Prüfurteile bleiben unabhängig; die Ausbildungsleitung erteilt dafür keine fachlichen Weisungen.`}
 else if(n.kind==='leader'){label='Ausbildungsführung';scope=`${link}. Verbindliche fachliche Führung bei Lernzielen, Übungen und Lernberichten.`}
 else if(id===S.organisation.root||id===S.organisation.coordinator){label='Ausbildungsführung';scope=`${link}. Auch die zentrale Leitung untersteht ihr in der Aus- und Weiterbildung bei Lernzielen, Übungen und Lernberichten.`}
 else{label='Lernteilnahme';scope=`${link} führt die verbindliche Aus- und Weiterbildung bei Lernzielen, Übungen und Lernberichten.`}
 return `<section class="role-learning" aria-label="Ausbildungsbeziehung"><p><strong>${label}:</strong> ${scope}</p></section>`;
}
// Retain loaded ancestors of matching nodes, without fabricating missing roles.
function buildRoleDepartments(agents,query='',organisation=null){
 const byId=new Map(agents.map(a=>[a.id,a])),nodes=organisationNodes(organisation),q=String(query).trim().toLocaleLowerCase();
 const matches=id=>{const a=byId.get(id),n=nodes.get(id)||{};return a&&[id,a.name,a.description,n.title,n.domain,n.summary].join(' ').toLocaleLowerCase().includes(q)};
 const leaders=[...new Set(Array.isArray(organisation?.leaders)?organisation.leaders:[])];
 const paths=new Map(agents.map(a=>[a.id,configuredPath(a.id,nodes)]));
 const represented=new Set(),departments=[];
 const root=byId.get(organisation?.root)||null;if(root)represented.add(root.id);
 const coordinator=byId.get(organisation?.coordinator)||null;if(coordinator)represented.add(coordinator.id);
 const oversight=(Array.isArray(organisation?.oversight)?organisation.oversight:[]).map(id=>byId.get(id)).filter(Boolean);oversight.forEach(a=>represented.add(a.id));
 for(const leaderId of leaders){
  const order=new Map([...nodes.keys()].map((id,i)=>[id,i]));
  const all=agents.filter(a=>paths.get(a.id).includes(leaderId)&&!represented.has(a.id)).sort((a,b)=>order.get(a.id)-order.get(b.id));
  all.forEach(a=>represented.add(a.id));
  const config=nodes.get(leaderId)||{},manager=byId.get(leaderId),whole=!q||matches(leaderId)||String(config.domain||'').toLocaleLowerCase().includes(q);
  const selected=new Set();
  for(const a of all){const path=paths.get(a.id);if(whole||matches(a.id)){selected.add(a.id);for(const id of path)if(byId.has(id))selected.add(id);if(matches(a.id))for(const child of all)if(paths.get(child.id).includes(a.id))selected.add(child.id)}}
  const visible=all.filter(a=>selected.has(a.id));
  if(!visible.length)continue;
  const tree=new Map(visible.filter(a=>a.id!==leaderId).map(a=>[a.id,{...a,meta:nodes.get(a.id)||{},children:[]}]));
  const children=[];
  for(const a of tree.values()){
   const actualParent=nodes.get(a.id)?.parent,path=paths.get(a.id).slice(0,-1).reverse();
   const nearest=path.find(id=>tree.has(id)||id===leaderId&&manager);
   a.parentMissing=Boolean(actualParent&&!byId.has(actualParent));
   if(nearest&&tree.has(nearest))tree.get(nearest).children.push(a);else children.push(a);
  }
  departments.push({id:leaderId,title:config.domain||manager?.name||'Bereich',manager:manager&&selected.has(leaderId)?manager:undefined,children,members:visible.filter(a=>a.id!==leaderId)});
 }
 const extra=agents.filter(a=>!represented.has(a.id)&&(!q||matches(a.id)));
 return {configured:nodes.size>0,root,coordinator,oversight,departments,extra};
}
function personCard({id,name,subtitle,role,kind='agent',root=false,depth=0,placeholder=false,level='',compact=false}){
 const identity=kind==='thread'&&!root?id:(role||id),state=typeof S==='undefined'?{}:S;
 const active=kind==='thread'?state.running?.has(id):(state.threads||[]).some(t=>t.agentId===id&&state.running?.has(t.id));
 const attr=placeholder?'':`data-${kind==='agent'?'agent':'thread'}="${esc(id)}"`;
 const label=level||(root?(kind==='agent'?'Gesamtkoordination':'Hauptchat'):kind==='thread'?'Subagent · Ebene '+depth:roleLevel(id));
 const status=active?'<span class="person-state working"><i></i>Arbeitet in dieser App</span>':placeholder?'<span class="person-state">Übergeordneter Verlauf</span>':'';
 return `<${placeholder?'div':'button'} class="person-card ${root?'person-lead':''} ${compact?'person-compact':''} ${active?'person-working':''}" ${attr} style="--person:${personColor(identity)}" data-node="${esc(id)}" ${placeholder?'':`aria-label="${esc(name)} – ${kind==='agent'?'Agent öffnen':'Verlauf öffnen'}${active?' – arbeitet in dieser App':''}"`}>${personSVG(identity,root&&kind==='thread'?'coordination':undefined)}<span class="person-info"><span class="person-level">${esc(label)}</span><strong class="${/^[^\s-]+$/.test(String(name??''))?'person-name-compound':''}">${esc(name)}</strong>${subtitle?`<span class="person-subtitle">${esc(subtitle)}</span>`:''}${status}</span>${placeholder?'':'<span class="person-arrow" aria-hidden="true">↗</span>'}</${placeholder?'div':'button'}>`;
}
function renderRoleNavigation(agents,organisation,current=''){
 const byId=new Map(agents.map(a=>[a.id,a])),ids=[organisation?.root,organisation?.coordinator,...(organisation?.leaders||[])].filter(id=>byId.has(id)),unique=[...new Set(ids)],primary=new Set(unique);
 const button=a=>`<button class="navbtn navagent ${a.id===organisation?.coordinator?'nav-coordinator':''} ${current===a.id?'active':''}" data-agent="${esc(a.id)}">${avatar(a,true)}<span>${esc(a.name)}${a.id===organisation?.coordinator?'<small>Ausführungskoordination</small>':''}</span></button>`;
 const rest=agents.filter(a=>!primary.has(a.id));
 if(!unique.length)return rest.map(button).join('');
 return unique.map(id=>button(byId.get(id))).join('')+(rest.length?`<details class="nav-specialists" ${rest.some(a=>a.id===current)?'open':''}><summary>${unique.length?'Prüfung & Fachagenten':'Alle Agenten'}<span>${rest.length}</span></summary>${rest.map(button).join('')}</details>`:'');
}
function defaultJobAgent(aid,agents,organisation){
 const available=id=>agents.some(a=>a.id===id);
 if(aid)return available(aid)?aid:'';
 if(organisation?.root)return available(organisation.root)?organisation.root:'';
 return agents[0]?.id||'';
}
function renderAgentAncestry(id){
 const nodes=organisationNodes(S.organisation),n=nodes.get(id);if(!n)return '<p class="role-unassigned">Noch keinem Bereich zugeordnet</p>';
 const path=configuredPath(id,nodes),parents=path.slice(0,-1).map(aid=>agent(aid)).filter(Boolean);
 return `<nav class="role-breadcrumb" aria-label="Zuständigkeit">${parents.map(a=>`<button data-agent="${esc(a.id)}">${esc(a.name)}</button><span aria-hidden="true">/</span>`).join('')}${n.parent&&!agent(n.parent)?'<span>Übergeordnete Rolle nicht geladen / </span>':''}<span>${esc(roleLevel(id))}</span></nav>${renderLearningRelationship(id)}`;
}
function renderAgentTeam(id){
 const children=(S.organisation?.nodes||[]).filter(n=>n.parent===id).map(n=>agent(n.id)).filter(Boolean);if(!children.length)return '';
 return `<section class="agent-team"><div class="sectionhead"><h2>Direkt unterstellt</h2><span>${children.length} ${children.length===1?'Agent':'Agenten'}</span></div><div class="agent-team-cards">${children.map(a=>personCard({id:a.id,name:a.name,subtitle:roleSummary(a),role:a.id,compact:true})).join('')}</div></section>`;
}

// Reconstruct only observed parent relationships. Include missing ancestors as
// placeholders, and break corrupt cycles instead of dropping/hanging branches.
function buildTeamForest(items,rootId){
 const nodes=new Map(items.map(t=>[t.id,{...t,children:[]}]));
 for(const t of items){for(const p of t.lineage||[]){if(p.id!==rootId&&!nodes.has(p.id))nodes.set(p.id,{id:p.id,name:p.name,placeholder:true,parentId:rootId,children:[]})}}
 for(const t of items){const chain=t.lineage||[];for(let i=0;i<chain.length;i++){const p=nodes.get(chain[i].id);if(p?.placeholder)p.parentId=i?chain[i-1].id:rootId}}
 const roots=[];
 for(const node of nodes.values()){
  let p=nodes.get(node.parentId),seen=new Set([node.id]),cursor=p,cycle=false;
  while(cursor){if(seen.has(cursor.id)){cycle=true;break}seen.add(cursor.id);cursor=nodes.get(cursor.parentId)}
  if(p&&!cycle&&p.id!==rootId)p.children.push(node);else roots.push(node);
 }
 return roots;
}
function teamBranch(node,depth=1){return `<div class="person-branch">${personCard({id:node.id,name:node.nickname||node.name,subtitle:node.taskLabel||node.agentRole||'Arbeitsauftrag',role:node.agentRole,kind:'thread',depth,placeholder:node.placeholder})}${node.children.length?`<div class="person-children">${node.children.map(n=>teamBranch(n,depth+1)).join('')}</div>`:''}</div>`}

function roleBranch(node,depth=1){
 return `<div class="role-branch" data-role-depth="${depth}">${node.parentMissing?'<span class="missing-parent">Übergeordnete Rolle nicht geladen</span>':''}${personCard({id:node.id,name:node.name,role:node.id,compact:true})}${node.children.length?`<div class="role-children">${node.children.map(n=>roleBranch(n,depth+1)).join('')}</div>`:''}</div>`;
}
function teamGraphContent(){
 const selected=groups().find(x=>x.id===teamRoot),actual=Boolean(selected&&teamRoot!=='roles'),q=teamQuery.toLocaleLowerCase();
 if(actual){
  const children=selected.children,matching=children.filter(t=>[t.name,t.taskLabel,t.agentRole].join(' ').toLocaleLowerCase().includes(q));
  const keep=new Set(matching.map(t=>t.id));for(const t of matching)for(const p of t.lineage||[])keep.add(p.id);
  const visible=children.filter(t=>keep.has(t.id)),forest=buildTeamForest(visible,selected.id);
  return {actual,number:children.length,graph:`<svg class="team-wires" id="teamWires" aria-hidden="true"></svg><div class="team-leader">${personCard({id:selected.id,name:selected.name,subtitle:children.length+' gespeicherte Subagenten',kind:'thread',root:true})}</div><div class="project-branches">${forest.map(n=>`<section class="project-branch" data-team-branch>${teamBranch(n)}</section>`).join('')||'<p class="team-empty">Keine passenden Subagenten gefunden.</p>'}</div>`};
 }
 const model=buildRoleDepartments(S.agents,q,S.organisation);
 if(!model.configured){
  const cards=model.extra.map(a=>personCard({id:a.id,name:a.name,role:a.id,subtitle:a.description,compact:true})).join('');
  const empty=S.agents.length?'Keine Agenten zur Suche gefunden.':'Erstelle deinen ersten Agenten über „Agent erstellen“.';
  return {actual:false,number:S.agents.length,graph:cards?`<section class="additional-members" aria-label="Agenten">${cards}</section>`:`<p class="team-empty">${empty}</p>`};
 }
 const executive=model.root?personCard({id:model.root.id,name:model.root.name,role:model.root.id,root:true,level:roleLevel(model.root.id)}):'<p class="team-empty">Die zentrale Rolle ist nicht geladen.</p>';
 const coordination=model.coordinator?`<div class="org-coordinator">${personCard({id:model.coordinator.id,name:model.coordinator.name,role:model.coordinator.id,compact:true,level:'Ausführungskoordination'})}</div>`:S.organisation?.coordinator?'<p class="missing-parent">Ausführungskoordination nicht geladen</p>':'';
 const oversight=model.oversight.map(a=>personCard({id:a.id,name:a.name,role:a.id,compact:true,level:'Unabhängige Prüfung'})).join('');
 const learning=renderLearningLeadership();
 const departments=model.departments.map(d=>`<section class="role-column" data-department="${esc(d.id)}" style="--department:${personColor(d.id)}"><div class="department-caption"><h3>${esc(d.title)}</h3></div><div class="department-leader">${d.manager?personCard({id:d.manager.id,name:d.manager.name,role:d.manager.id,level:'Bereichsleitung'}):'<p class="missing-leader">Bereichsleitung nicht geladen</p>'}</div><div class="role-members">${d.children.map(n=>roleBranch(n)).join('')||'<p class="team-small-empty">Keine weiteren Fachagenten geladen</p>'}</div></section>`).join('');
 return {actual:false,number:S.agents.length,graph:`<svg class="team-wires" id="teamWires" aria-hidden="true"></svg><div class="org-command"><div class="org-executive">${executive}${coordination}</div>${oversight?`<section class="org-oversight" aria-label="Unabhängige Aufsicht"><h2 class="org-caption">Unabhängige Prüfung</h2><div class="oversight-cards">${oversight}</div></section>`:''}</div><div class="role-columns" aria-label="Fachbereiche">${departments||'<p class="team-empty">Keine passenden Bereiche gefunden.</p>'}</div>${learning}${model.extra.length?`<section class="role-additional"><div class="org-section-title"><h2>Nicht zugeordnet</h2><span>${model.extra.length} geladene Rollen</span></div><div class="additional-members">${model.extra.map(a=>personCard({id:a.id,name:a.name,role:a.id,compact:true})).join('')}</div></section>`:''}`};
}
function updateTeamGraph(){
 const graph=$('#teamGraph');if(!graph)return;
 const content=teamGraphContent();graph.innerHTML=content.graph;graph.dataset.mode=content.actual?'project':'roles';
 requestAnimationFrame(drawTeamWires);
}
function renderTeam(){
 teamRenderKey=teamDataKey();if(teamObserver)teamObserver.disconnect();
 const g=groups();if(teamRoot!=='roles'&&!g.some(x=>x.id===teamRoot))teamRoot='roles';
 const content=teamGraphContent(),actual=content.actual;
 $('#content').innerHTML=`<div class="hero team-hero"><h1>${actual?'Projektteam':'Mein Team'}</h1><button class="primary" data-newjob="">＋ Auftrag geben</button></div>
 <div class="team-toolbar"><div class="team-view"><label for="teamProject">Ansicht</label><select id="teamProject"><option value="roles">Alle Bereiche</option>${g.map(x=>`<option value="${esc(x.id)}">${esc(x.name)} · ${x.children.length} Subagenten</option>`).join('')}</select></div><div class="team-search"><label for="teamSearch">Agenten finden</label><input id="teamSearch" type="search" placeholder="Agent oder Aufgabe suchen" value="${esc(teamQuery)}"></div><div class="team-archive"><label for="teamArchive">Verläufe</label><select id="teamArchive"><option value="false">Aktuelle</option><option value="true">Archivierte</option></select></div><button class="secondary" data-create="1">＋ Agent erstellen</button></div>
 <section class="team-universe ${actual?'project-universe':''}" aria-label="${actual?'Projekt-Hierarchie':'Organisationsübersicht der Bereiche und Fachagenten'}"><div class="universe-top"><span>${content.number} ${actual?'gespeicherte Subagenten':'Rollen'}</span>${S.running.size?`<span class="team-activity"><i></i>${S.running.size} ${S.running.size===1?'Auftrag läuft':'Aufträge laufen'} in dieser App</span>`:''}</div><div class="team-graph" id="teamGraph" data-mode="${actual?'project':'roles'}">${content.graph}</div><div class="universe-bottom"><span class="wire-legend">${actual?'Gespeicherte Elternbeziehungen':'Operative Führung'}</span><span>${actual?'Andere Codex-Fenster: gespeicherter Stand':'Agent anklicken für Details & Aufträge'}</span></div></section>`;
 $('#teamProject').value=teamRoot;$('#teamArchive').value=String(S.archived);
 $('#teamProject').onchange=e=>{teamRoot=e.target.value;teamQuery='';renderTeam()};
 $('#teamSearch').oninput=e=>{teamQuery=e.target.value;updateTeamGraph()};
 $('#teamArchive').onchange=async e=>{S.archived=e.target.value==='true';await refresh()};
 teamObserver=new ResizeObserver(drawTeamWires);teamObserver.observe($('#teamGraph'));requestAnimationFrame(drawTeamWires);
}
function drawTeamWires(){
 const graph=$('#teamGraph'),svg=$('#teamWires');if(!graph||!svg)return;
 const box=graph.getBoundingClientRect();
 svg.setAttribute('width',box.width);svg.setAttribute('height',graph.scrollHeight);
 if(graph.dataset.mode==='project'){
  const lead=graph.querySelector('.team-leader .person-card');if(!lead)return;
  const r=lead.getBoundingClientRect(),sx=r.left+r.width/2-box.left,sy=r.bottom-box.top;
  svg.innerHTML=[...graph.querySelectorAll('[data-team-branch]')].map(el=>{const card=el.querySelector('.person-card');if(!card)return '';const b=card.getBoundingClientRect(),left=b.left-box.left,gutter=left-9,y=b.top+b.height/2-box.top;return `<path d="M ${sx} ${sy} V ${sy+20} H ${gutter} V ${y} H ${left}"/><circle cx="${left}" cy="${y}" r="2"/>`}).join('');
  return;
 }
 const nodes=organisationNodes(S.organisation),cards=new Map([...graph.querySelectorAll('.person-card[data-node]')].map(el=>[el.dataset.node,el])),paths=[];
 const leaderTops=[...cards.values()].filter(el=>el.closest('.department-leader')).map(el=>el.getBoundingClientRect().top-box.top),firstRow=Math.min(...leaderTops);
 for(const [id,card] of cards){
  const n=nodes.get(id),parent=cards.get(n?.parent);if(!parent||n?.kind==='oversight')continue;
  const a=parent.getBoundingClientRect(),b=card.getBoundingClientRect(),sx=a.left+a.width/2-box.left,sy=a.bottom-box.top,tx=b.left+b.width/2-box.left,ty=b.top-box.top;
  let d;
  if(card.closest('.org-coordinator'))d=`M ${sx} ${sy} V ${ty}`;
  else if(card.closest('.department-leader')){
   const y=Math.max(sy+12,ty-36),firstBus=Math.max(sy+12,firstRow-36);
   d=ty>firstRow+16?`M ${sx} ${sy} V ${firstBus} H 5 V ${y} H ${tx} V ${ty}`:`M ${sx} ${sy} V ${y} H ${tx} V ${ty}`;
  }
  else if(card.closest('.role-branch')){const left=b.left-box.left,gutter=left-8,y=b.top+b.height/2-box.top;d=`M ${sx} ${sy} V ${sy+7} H ${gutter} V ${y} H ${left}`}
  else continue;
  paths.push(`<path d="${d}" style="--wire:${personColor(id)}"/>`);
 }
 svg.innerHTML=paths.join('');
}
