'use strict';
(()=>{
  const view=document.getElementById('mail-view'),reader=document.getElementById('reader');
  const layout=view.querySelector('.mail-layout'),bulk=view.querySelector('.bulk-bar');
  const options=document.createElement('details'),summary=document.createElement('summary');
  options.className='mail-bulk-options';summary.textContent='Operacje grupowe';options.append(summary);
  bulk.before(options);options.append(bulk);
  const filterFields=view.querySelector('.mail-filters');
  let filters=filterFields.closest('details');
  if(!filters){
    filters=document.createElement('details');filters.className='filter-panel';
    const name=document.createElement('summary');name.textContent='Filtry i układ';
    filterFields.before(filters);filters.append(name,filterFields);
  } else filters.querySelector('summary').textContent='Filtry i układ';
  const tools=document.createElement('div');
  tools.className='mail-options';filters.before(tools);tools.append(filters,options);
  const preference=view.querySelector('.mail-layout-choice');
  if(preference)filters.append(preference);
  const list=document.getElementById('messages'),more=document.getElementById('next-page');
  let lastAttempt='';
  function appendOlder(){
    if(!['inbox','custom:INBOX'].includes(state.view)||more.disabled||list.hasAttribute('aria-busy')||list.clientHeight===0)return;
    const tail=state.pageMessages.at(-1)?.uid;
    const key=[state.account,state.view,state.q,state.era,state.filter,state.pageSize,state.validity,tail].join('|');
    if(tail&&key!==lastAttempt&&list.scrollHeight-list.scrollTop-list.clientHeight<130){
      lastAttempt=key;more.click();
    }
  }
  list.addEventListener('scroll',appendOlder,{passive:true});
  // Keep the keyboard-accessible manual control available, including after a transport error.
  more.addEventListener('click',e=>{if(e.isTrusted&&!more.disabled)lastAttempt='';},true);
  list.addEventListener('scroll',()=>{if(list.scrollHeight-list.scrollTop-list.clientHeight>200)lastAttempt='';},{passive:true});
  bulk.addEventListener('change',()=>{if(bulk.classList.contains('has-selection'))options.open=true;});
  document.getElementById('messages').addEventListener('change',e=>{if(e.target.matches('[data-select-uid]')&&e.target.checked)options.open=true;});
  let lastUid=null;
  function decorate(){
    const heading=reader.querySelector('h2'),flags=reader.querySelector('.reader-tools');
    const hasMessage=Boolean(reader.querySelector('.message-meta'));
    if(!hasMessage){layout.classList.remove('mail-reading');lastUid=null;return;}
    if(!reader.querySelector('.mobile-list-back')){
      const back=document.createElement('button');back.type='button';back.className='mobile-list-back secondary';back.textContent='← Wróć do listy';
      back.onclick=()=>{layout.classList.remove('mail-reading');document.querySelector('#messages .selected [data-uid]')?.focus({preventScroll:true});};
      reader.prepend(back);
    }
    if(flags&&!flags.closest('details')){
      const extra=document.createElement('details'),name=document.createElement('summary');
      extra.className='reader-options';name.textContent='Opcje wiadomości';extra.append(name);flags.before(extra);
      const display=reader.querySelector('.display-tools');extra.append(flags);if(display)extra.append(display);
    }
    if(heading&&lastUid!==state.selected){lastUid=state.selected;reader.scrollTop=0;layout.classList.add('mail-reading');}
  }
  new MutationObserver(decorate).observe(reader,{childList:true});
  document.getElementById('messages').addEventListener('click',e=>{if(e.target.closest('[data-uid]')&&reader.querySelector('.message-meta'))layout.classList.add('mail-reading');});
})();
(()=>{
  const layout=document.querySelector('#mail-view .mail-layout'),main=layout.closest('main');
  const fit=()=>{if(innerWidth<=820&&!document.getElementById('mail-view').hidden){
    const y=layout.getBoundingClientRect().top+window.scrollY;
    layout.style.setProperty('--mail-room',Math.max(225,innerHeight-y-6)+'px');
  }};
  for(const el of [document.querySelector('#app .sidebar'),main.querySelector('header'),main.querySelector('.toolbar'),main.querySelector('.mail-options')])if(el)new ResizeObserver(fit).observe(el);
  window.addEventListener('resize',fit);fit();
})();
