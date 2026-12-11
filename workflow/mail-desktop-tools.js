'use strict';

(() => {
  const app = document.getElementById('app');
  const inbox = document.getElementById('mail-view');
  const title = document.getElementById('page-title');
  const header = app?.querySelector('main > header');
  if (!header || !inbox || !title) return;
  const desktop = window.matchMedia('(min-width: 821px) and (hover: hover) and (pointer: fine)');
  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.id = 'mail-tools-toggle';
  trigger.className = 'secondary';
  trigger.textContent = 'Szukaj i narzędzia';
  trigger.setAttribute('aria-controls', 'mail-tools-panel');
  trigger.setAttribute('aria-expanded', 'false');

  const panel = document.createElement('section');
  panel.id = 'mail-tools-panel';
  panel.hidden = true;
  panel.setAttribute('aria-labelledby', trigger.id);
  const homes = new Map();
  let pinned = false;
  let timer;
  function close(returnFocus = false) {
    clearTimeout(timer);
    pinned = false;
    panel.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
    if (returnFocus) trigger.focus({preventScroll: true});
  }
  function open() {
    clearTimeout(timer);
    if (!panel.isConnected) return;
    panel.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
  }
  function attach() {
    if (panel.isConnected) return;
    const controls = inbox.querySelector(':scope > .toolbar');
    if (!controls) return;
    const extras = inbox.querySelectorAll(':scope > :is(.mail-options, .filter-panel, .mail-filters, .bulk-bar, .mail-layout-choice, button.text-button)');
    for (const node of [controls, ...extras, header.querySelector('.header-right')]) {
      if (!node) continue;
      const home = document.createComment('mail-tools');
      node.before(home);
      homes.set(node, home);
      panel.append(node);
    }
    header.append(trigger, panel);
    app.classList.add('mail-desktop');
  }
  function detach() {
    if (!panel.isConnected) return;
    close();
    for (const [node, home] of homes) home.replaceWith(node);
    homes.clear();
    trigger.remove();
    panel.remove();
    app.classList.remove('mail-desktop');
  }
  // A click holds the drawer open for selection and typing. Passing over it is temporary.
  trigger.addEventListener('click', () => {
    if (pinned) { close(); return; }
    open();
    pinned = true;
  });
  header.addEventListener('pointerover', event => {
    if (!panel.isConnected || event.pointerType !== 'mouse') return;
    clearTimeout(timer);
    if (event.target.closest('.mail-compose-actions,#compose')) return;
    if (panel.hidden) timer = setTimeout(open, 120);
  });
  header.addEventListener('pointerleave', () => {
    clearTimeout(timer);
    if (!pinned && !panel.contains(document.activeElement)) timer = setTimeout(close, 240);
  });
  document.addEventListener('pointerdown', event => {
    if (!panel.hidden && !panel.contains(event.target) && !trigger.contains(event.target)) close();
  });
  document.addEventListener('focusin', event => {
    if (!panel.hidden && !panel.contains(event.target) && event.target !== trigger) close();
  });
  document.addEventListener('keydown', event => {
    if (!panel.hidden && event.key === 'Escape' && !document.querySelector('dialog[open]')) {
      event.preventDefault();
      close(true);
    }
  });
  panel.addEventListener('click', event => {
    if (event.target.closest('#search-button')) close(true);
  });
  panel.addEventListener('keydown', event => {
    if (event.target.id === 'search' && event.key === 'Enter') close(true);
  });

  function sync() {
    if (!desktop.matches || inbox.hidden || app.hidden) detach();
    else attach();
  }
  // Release the original controls before the phone menu collects them. On the way
  // back, wait until the phone menu has put every control in its original place.
  desktop.addEventListener('change', () => {
    if (!desktop.matches) detach();
    else requestAnimationFrame(sync);
  });
  const visibility = new MutationObserver(sync);
  for (const node of [app, inbox]) visibility.observe(node, {attributes:true, attributeFilter:['hidden']});
  new MutationObserver(() => {
    if (panel.isConnected) close();
  }).observe(title, {childList:true, characterData:true, subtree:true});
  sync();
})();
