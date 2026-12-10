'use strict';
(() => {
  const page = new URL(location.href);
  const fromMail=page.pathname==='/workflow/from-mail';
  if (!fromMail && page.searchParams.get('view') !== 'assign') return;
  const key = 'prohouse-task-from-mail';
  let data;
  // The fragment is private to this tab. The web server and its access logs never receive it.
  if (page.hash.startsWith('#mail=')) {
    try {
      const incoming = JSON.parse(decodeURIComponent(page.hash.slice(6)));
      if (typeof incoming === 'object' && incoming !== null) {
        data = {time: Date.now()};
        for (const k of ['subject', 'email', 'name', 'phone'])
          data[k] = typeof incoming[k] === 'string' ? incoming[k].slice(0,350) : '';
        try { sessionStorage.setItem(key, JSON.stringify(data)); } catch {}
      }
    } catch {}
    history.replaceState(null, '', page.pathname + page.search);
  }
  if (fromMail) { location.replace('/workflow/sso/start'); return; }
  const contact = document.querySelector('[data-contact]');
  if (!contact) return;
  if (!data) {
    try { data = JSON.parse(sessionStorage.getItem(key) || 'null'); } catch {}
  }
  try { sessionStorage.removeItem(key); } catch {}
  const fields = contact.closest('form').elements;
  const sync = () => {
    contact.hidden = !fields.with_client.checked;
    contact.disabled = contact.hidden;
    const existing = !!fields.client_id.value;
    const personal = contact.querySelector('[data-new-customer]');
    personal.hidden = existing;
    personal.querySelectorAll('input,textarea').forEach(el => {el.disabled=existing;});
  };
  if (data && Date.now() - data.time < 1800000) {
    fields.title.value = data.subject;
    fields.source.value = data.subject;
    if (data.subject) document.querySelector('[data-source]').textContent = 'Z wiadomości „' + data.subject + '”';
    fields.email.value = data.email;
    fields.name.value = data.name;
    fields.phone.value = data.phone;
    const matches = data.email ? [...fields.client_id.options].filter(o => o.dataset.email?.toLowerCase() === data.email.toLowerCase()) : [];
    if (matches.length === 1) fields.client_id.value = matches[0].value;
  }
  fields.with_client.addEventListener('change',sync);
  fields.client_id.addEventListener('change',sync);
  fields.start.addEventListener('change',()=>{fields.due.min=fields.start.value;if(fields.due.value<fields.start.value)fields.due.value=fields.start.value;});
  fields.assignee.required=true;
  fields.title.required=true;
  fields.due.min=fields.start.value;
  sync();
})();
