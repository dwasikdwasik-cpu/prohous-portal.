'use strict';

(() => {
  const panel = document.createElement('dialog');
  panel.className = 'ph-file-share';
  panel.setAttribute('aria-labelledby', 'ph-file-share-title');
  panel.innerHTML = `<form method="dialog"><h2 id="ph-file-share-title">Udostępnij pliki</h2>
    <button class="secondary" value="close" aria-label="Zamknij okno">Zamknij</button></form>
    <div class="ph-choices"></div><p role="status" aria-live="polite"></p>
    <button class="primary ph-send" type="button">Wybierz aplikację</button>`;
  document.body.append(panel);
  const choices = panel.querySelector('.ph-choices');
  const status = panel.querySelector('[role=status]');
  const send = panel.querySelector('.ph-send');
  const nato = () => typeof navigator.share === 'function' && typeof navigator.canShare === 'function';
  const fallback = 'Zapisz plik przyciskiem „Pobierz”, a następnie otwórz go lub dołącz w wybranej aplikacji.';
  const types = {
    pdf: 'application/pdf', jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', heic: 'image/heic',
    gif: 'image/gif', webp: 'image/webp', txt: 'text/plain', csv: 'text/csv', zip: 'application/zip',
    mp4: 'video/mp4', mov: 'video/quicktime', mp3: 'audio/mpeg', eml: 'message/rfc822',
    docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    pptx: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  };
  let operation;
  function reset() {
    operation?.abort();
    operation = undefined;
    for (const link of choices.querySelectorAll('a[href^="blob:"]')) URL.revokeObjectURL(link.href);
    choices.replaceChildren();
    send.onclick = null;
  }
  panel.addEventListener('close', reset);
  function open(items) {
    if (!items.length || panel.open) return;
    reset();
    const owner = operation = new AbortController();
    const local = new Map();
    const boxes = items.map(item => {
      const row = document.createElement('div');
      row.className = 'ph-share-row';
      const label = document.createElement('label');
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = true;
      label.append(check, document.createTextNode(item.name));
      const link = document.createElement('a');
      link.textContent = 'Pobierz';
      link.download = item.name;
      link.href = item.file ? URL.createObjectURL(item.file) : item.url;
      link.setAttribute('aria-label', 'Pobierz ' + item.name);
      row.append(label, link);
      choices.append(row);
      return check;
    });
    function update(message = '') {
      const selected = items.filter((_, i) => boxes[i].checked);
      send.hidden = true;
      send.disabled = false;
      send.onclick = null;
      status.textContent = message;
      if (!selected.length) {status.textContent = 'Wybierz co najmniej jeden plik.'; return;}
      if (!nato()) {status.textContent = fallback; return;}
      const files = selected.map(item => item.file || local.get(item.url));
      if (files.some(file => !file)) {
        send.hidden = false;
        send.textContent = 'Przygotuj do udostępnienia';
        send.onclick = async () => {
          send.disabled = true;
          boxes.forEach(check => {check.disabled = true;});
          try {
            for (const [i, item] of selected.entries()) {
              if (item.file || local.has(item.url)) continue;
              status.textContent = 'Przygotowywanie pliku ' + (i + 1) + ' z ' + selected.length + '…';
              const response = await fetch(item.url, {credentials: 'same-origin', mode: 'same-origin',
                redirect: 'error', cache: 'no-store', signal: owner.signal});
              if (!response.ok || !/^attachment\b/i.test(response.headers.get('Content-Disposition') || ''))
                throw Error('Nie udało się pobrać pliku. Sprawdź połączenie i dostęp do skrzynki.');
              const blob = await response.blob();
              if (owner.signal.aborted) return;
              const extension = item.name.split('.').pop().toLowerCase();
              local.set(item.url, new File([blob], item.name, {type: types[extension] || blob.type || 'application/octet-stream'}));
            }
            if (!owner.signal.aborted) update();
          } catch (error) {
            if (!owner.signal.aborted) update('Nie udało się przygotować plików. Spróbuj ponownie lub wybierz „Pobierz”.');
          } finally {
            if (!owner.signal.aborted) boxes.forEach(check => {check.disabled = false;});
          }
        };
        return;
      }
      if (!navigator.canShare({files})) {status.textContent = fallback; return;}
      send.hidden = false;
      send.textContent = 'Wybierz aplikację';
      send.onclick = async () => {
        try {
          // A separate tap preserves user activation on iOS, including after a slow download.
          await navigator.share({files});
          if (!owner.signal.aborted) panel.close();
        } catch (error) {
          if (!owner.signal.aborted) status.textContent = error.name === 'AbortError'
            ? 'Anulowano wybór aplikacji.' : fallback;
        }
      };
    }
    boxes.forEach(box => box.addEventListener('change', () => update()));
    update();
    panel.showModal();
  }

  const containers = [
    ['#reader .attachments', 'a[href^="/api/message/"]'],
    ['#drive-items', 'a[download][href^="/api/drive/files/"]'],
    ['#saved-draft-files', 'a[download][href^="/api/drafts/"]'],
    ['#attachment-export-status', 'a[href^="/api/attachment-exports/"]'],
    ['#transfer-folders .transfer-card', 'a[data-ph-transfer]'],
    ['#file-list', '.file-chip [data-remove-file]'],
  ];
  const attached = new WeakSet();
  function itemFor(el) {
    if (el.hasAttribute('data-remove-file')) {
      const file = composeFiles[Number(el.dataset.removeFile)];
      return file && {name: file.name, file};
    }
    const url = new URL(el.href, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith('/api/')) return;
    let name = el.dataset.phName || el.getAttribute('download');
    if (!name && url.pathname.startsWith('/api/drive/')) name = el.closest('article')?.querySelector('h3')?.textContent;
    if (!name && url.pathname.endsWith('/eml')) name = 'wiadomosc-' + url.pathname.split('/')[3] + '.eml';
    if (!name) name = el.textContent.replace(/^↓\s*/, '').replace(/\s+·\s+[\d.,\s]+\s*(B|KB|MB|GB)$/i, '');
    return {name: name || 'plik', url: url.href};
  }
  function button(text, fn) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'secondary ph-share-action';
    b.textContent = text;
    b.addEventListener('click', fn);
    return b;
  }
  function decorate() {
    for (const [selector, child] of containers) {
      for (const box of document.querySelectorAll(selector)) {
        const getItems = () => Array.from(box.querySelectorAll(child));
        const entries = getItems();
        for (const el of entries) {
          if (attached.has(el)) continue;
          const item = itemFor(el);
          if (!item) continue;
          const b = button('Udostępnij', () => {const current = itemFor(el); if (current) open([current]);});
          b.setAttribute('aria-label', 'Udostępnij plik ' + item.name);
          el.after(b);
          attached.add(el);
        }
        const groupItems = () => getItems().filter(el => !el.href || !new URL(el.href).pathname.endsWith('/eml'));
        const group = box.querySelector('[data-ph-group]');
        if (groupItems().length > 1 && !group) {
          const b = button('Udostępnij kilka plików', () => open(groupItems().map(itemFor).filter(Boolean)));
          b.dataset.phGroup = 'true';
          box.append(b);
        } else if (groupItems().length < 2 && group) group.remove();
      }
    }
    const preview = document.querySelector('#preview-download');
    if (preview && !attached.has(preview)) {
      preview.after(button('Udostępnij plik', () => {
        const item = itemFor(preview);
        if (item) open([{...item, name: document.querySelector('#preview-title').textContent || item.name}]);
      }));
      attached.add(preview);
    }
    for (const el of document.querySelectorAll('#transfer-folders .transfer-card a[target="_blank"]')) {
      if (attached.has(el) || typeof navigator.share !== 'function') continue;
      const link = new URL(el.href);
      if (link.origin !== location.origin || !link.pathname.startsWith('/pobierz/')) continue;
      el.after(button('Udostępnij link do folderu', async () => {
        try {await navigator.share({url: el.href});}
        catch (error) {if (error.name !== 'AbortError') notice('Użyj przycisku „Kopiuj link”.', true);}
      }));
      attached.add(el);
    }
  }
  // The existing server ZIP export calls this after its authenticated job completes.
  window.proHouseShareArchive = link => {
    const item = itemFor(link);
    if (item) open([item]);
  };

  let pending = false;
  function refresh() {
    if (pending) return;
    pending = true;
    queueMicrotask(() => {pending = false; decorate();});
  }
  for (const id of ['reader', 'drive-items', 'saved-draft-files', 'attachment-export-status', 'transfer-folders', 'file-list']) {
    const el = document.getElementById(id);
    if (el) new MutationObserver(refresh).observe(el, {childList: true, subtree: true});
  }
  decorate();
})();
