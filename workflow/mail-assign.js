'use strict';
(() => {
  const home = 'https://polecenia.prohous.pl/?view=assign';
  const compose = document.getElementById('compose');
  if (!compose) return;
  function launch(message) {
    let url = home;
    if (message) {
      const from = String(message.from || '');
      const to = String(message.to || '');
      const outgoing = state.view === 'sent' || (/@prohous\.pl(?:[>\s,;]|$)/i.test(from)
        && (to.match(/[\w.+%-]+@[\w.-]+\.[a-z]{2,}/ig) || []).some(v=>!/@prohous\.pl$/i.test(v)));
      const address = String(outgoing ? message.to || '' : message.from || '');
      const emails = [...new Set(address.match(/[\w.+%-]+@[\w.-]+\.[a-z]{2,}/ig) || [])];
      const email = emails.length === 1 ? emails[0] : '';
      const name = email ? address.split('<')[0].trim().replace(/^"|"$/g,'') : '';
      const text = String(message.text || '').split(/^>|^On .+wrote:|^Od:|^From:|^-----Original Message-----/im)[0];
      const numbers = outgoing ? [] : [...new Set(Array.from(text.matchAll(/\b(?:tel(?:efon)?\.?|kom\.?)\s*[:.]?\s*(\+?\d[\d ()-]{6,20}\d)/gi), x=>x[1].trim()))];
      const data = {subject:String(message.subject||'').slice(0,350), email, name:name===email?'':name,
        phone:numbers.length===1 ? numbers[0] : ''};
      url += '#mail=' + encodeURIComponent(JSON.stringify(data));
    }
    window.open(url,'_blank','noopener,noreferrer');
  }
  function button(fn) {
    const b=document.createElement('button');
    b.type='button'; b.className='secondary'; b.textContent='Przypisz polecenie';
    b.addEventListener('click',fn);
    return b;
  }
  function fromCurrent() {
    const m=state.readerMessage;
    const displayed=document.querySelector('#reader .reader-tools');
    const activeMail=typeof isMailView==='function' && isMailView(state.view);
    launch(activeMail && displayed && m && m.uid===state.selected ? m : null);
  }
  compose.after(button(fromCurrent));
  const reader=document.getElementById('reader');
  if (!reader) return;
  const update=()=>{
    const bar=reader.querySelector('.reader-tools');
    if (!bar || bar.querySelector('[data-assign-command]')) return;
    const b=button(fromCurrent);
    b.dataset.assignCommand='1';
    b.title='Przypisz polecenie z tej wiadomości'; bar.prepend(b);
  };
  new MutationObserver(update).observe(reader,{childList:true,subtree:true});
  update();
})();
