let watchedChatRequest = null;

function watchedChatTime(seconds) {
  if (!Number.isFinite(seconds)) return 'Unbekannt';
  return new Date(seconds * 1000).toLocaleString('de-CH', {
    dateStyle: 'short', timeStyle: 'medium',
  });
}

function watchedChatMarkup(result) {
  if (result?.state === 'missing') {
    return '<div class="list empty">Für diesen Chat liegt noch kein gelesener Stand vor.</div>';
  }
  if (!['fresh', 'stale'].includes(result?.state) || !result.snapshot) {
    return '<div class="list empty">Der letzte Chatstand ist derzeit nicht lesbar.</div>';
  }

  const chat = result.snapshot;
  const status = {
    active: 'ChatGPT meldete den Chat als aktiv.',
    idle: 'ChatGPT meldete den Chat als inaktiv.',
    unknown: 'ChatGPT hat keinen eindeutigen Status gemeldet.',
  }[chat.status] || 'ChatGPT hat keinen eindeutigen Status gemeldet.';
  const age = result.state === 'stale' ? 'Veralteter Stand' : 'Letzter gelesener Stand';
  const messages = chat.messages.map(message => `
    <article class="message ${message.role === 'user' ? 'user' : ''}">
      <div class="role">${message.role === 'user' ? 'Du' : 'ChatGPT'}</div>
      <div class="body">${esc(message.text)}</div>
    </article>`).join('');

  return `<section class="subgroup" aria-labelledby="watchedChatName">
    <div class="subheading"><h2 id="watchedChatName">${esc(chat.projectTitle)} → ${esc(chat.chatTitle)}</h2><span class="badge">${age}</span></div>
    <p>${status}${chat.replyPending ? ' Zur neuesten Nachricht war noch keine Antwort sichtbar.' : ''}</p>
    <p class="smallnote">Zuletzt gelesen am ${esc(watchedChatTime(chat.observedAt))} · Im Original aktualisiert am ${esc(watchedChatTime(chat.sourceUpdatedAt))}</p>
  </section>
  <div class="sectionhead"><h2>Zuletzt gelesene Nachrichten</h2></div>
  <div class="messages">${messages || '<div class="empty">Zu diesem Stand sind keine Textnachrichten verfügbar.</div>'}</div>`;
}

function renderWatchedChat() {
  if ($('#watchedChat')) return;
  $('#content').innerHTML = `<h1>ChatGPT-Chat</h1>
    <p class="intro">Hier erscheint der zuletzt lokal bereitgestellte Chatstand. Neue Stände werden beim Aktualisieren geladen.</p>
    <div id="watchedChat" style="margin-top:24px"><p class="smallnote">Chatstand wird geladen …</p></div>`;
  void refreshWatchedChat();
}

function refreshWatchedChat() {
  const mount = $('#watchedChat');
  if (S.view !== 'watchedChat' || !mount) return;
  if (watchedChatRequest) return watchedChatRequest;

  watchedChatRequest = call('watchedChat').then(watchedChatMarkup).catch(
    () => '<div class="list empty">Der Chatstand kann gerade nicht geladen werden.</div>',
  ).then(markup => {
    if (S.view === 'watchedChat' && $('#watchedChat') === mount && mount.renderedMarkup !== markup) {
      mount.innerHTML = markup;
      mount.renderedMarkup = markup;
    }
  }).finally(() => {
    watchedChatRequest = null;
    if (S.view === 'watchedChat' && $('#watchedChat') !== mount) void refreshWatchedChat();
  });
  return watchedChatRequest;
}
