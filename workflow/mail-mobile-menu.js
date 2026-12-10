'use strict';

(() => {
  const app = document.getElementById('app');
  const sidebar = app?.querySelector('.sidebar');
  const brand = sidebar?.querySelector('.company-brand');
  const header = app?.querySelector('main > header');
  const inbox = document.getElementById('mail-view');
  const title = document.getElementById('page-title');
  if (!brand || !header || !inbox || !title) return;

  const media = window.matchMedia('(max-width: 820px)');
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.id = 'mobile-mail-menu-toggle';
  toggle.setAttribute('aria-controls', 'mobile-mail-menu');
  toggle.setAttribute('aria-expanded', 'false');
  toggle.textContent = 'Menu';

  const menu = document.createElement('div');
  menu.id = 'mobile-mail-menu';
  menu.setAttribute('role', 'region');
  menu.setAttribute('aria-labelledby', toggle.id);
  const actions = document.createElement('div');
  actions.className = 'mobile-menu-actions';
  const mailControls = document.createElement('div');
  mailControls.className = 'mobile-menu-inbox';
  const navigation = document.createElement('div');
  navigation.className = 'mobile-menu-navigation';
  const top = document.createElement('div');
  top.className = 'mobile-mail-header';
  const sections = [];
  const groups = [
    ['Poczta','[data-view=inbox],[data-view=sent],[data-view=drafts],[data-view=important],#outbox-open',true],
    ['Narzędzia','[data-view=drive],[data-view=transfers],[data-view=contacts],[data-view=calendar],#rules-open'],
    ['Foldery i ustawienia','[data-view=junk],[data-view=trash],[data-view=signature],[data-view=vacation],[data-view=settings]'],
    ['Administracja','[data-view=admin-deleted],[data-view=migration],[data-view=people],[data-view=audit]'],
    ['Portale ProHouse','.portal-links']
  ];
  menu.append(actions, navigation, mailControls);

  const places = [];
  let mounted = false;
  function move(node, where) {
    if (!node) return;
    const position = document.createComment('mobile-menu');
    node.before(position);
    places.push([node,position]);
    where.append(node);
  }
  function show(open, returnFocus = false) {
    menu.hidden = !open;
    if (open) menu.scrollTop=0;
    toggle.setAttribute('aria-expanded',String(open));
    if (returnFocus) toggle.focus({preventScroll:true});
  }
  function updateInbox() {
    mailControls.hidden = inbox.hidden;
  }
  function mount() {
    if (mounted) return;
    mounted=true;
    const sidebarItems=[...sidebar.children].filter(node=>node!==brand);
    const headerItems=[...header.children].filter(node=>!node.contains(title));
    const settings=[...inbox.children].filter(node=>node.matches('.toolbar,.mail-options,.mail-layout-choice,button.text-button'));
    const nav = sidebar.querySelector('nav');
    sidebar.prepend(top);
    move(brand,top);
    move(title,top);
    top.append(toggle);
    sidebar.append(menu);
    for(const node of headerItems)move(node,actions);
    for(const node of settings)move(node,mailControls);
    for(const node of sidebarItems)move(node,navigation);
    if (nav) {
      for (const [label,selector,primary] of groups) {
        const entries=[...nav.querySelectorAll(selector)];
        if (!entries.length) continue;
        const section=document.createElement(primary?'div':'details');
        section.className=primary?'mobile-mail-primary':'mobile-mail-section';
        if (!primary) {
          const labelNode=document.createElement('summary');
          labelNode.textContent=label;
          section.append(labelNode);
        } else {
          section.setAttribute('role','group');
          section.setAttribute('aria-label',label);
        }
        const grid=document.createElement('div');
        grid.className='mobile-mail-grid';
        section.append(grid);
        nav.append(section);
        sections.push(section);
        for (const entry of entries) move(entry,grid);
      }
    }
    app.classList.add('mail-phone');
    updateInbox();
    show(false);
  }
  function unmount() {
    if (!mounted) return;
    show(false);
    for (const [node,position] of places.splice(0).reverse()) position.replaceWith(node);
    for (const section of sections.splice(0)) section.remove();
    app.classList.remove('mail-phone');
    toggle.remove();
    top.remove();
    menu.remove();
    mounted=false;
  }
  function adapt(){if(media.matches)mount();else unmount();}
  toggle.addEventListener('click',()=>show(menu.hidden));
  document.addEventListener('pointerdown',event=>{
    if(mounted&&!menu.hidden&&!menu.contains(event.target)&&!toggle.contains(event.target)) show(false);
  });
  document.addEventListener('keydown',event=>{
    if(mounted&&!menu.hidden&&event.key==='Escape'){event.preventDefault();show(false,true);}
  });
  menu.addEventListener('click',event=>{
    const command=event.target.closest('button,a');
    if(!command)return;
    if(command.closest('.mobile-menu-actions,.mobile-menu-navigation')||
       ['search-button','run-bulk','create-folder','download-selected-files','multi-reply','multi-pdf','multi-remind'].includes(command.id))show(false);
  });
  menu.addEventListener('change',event=>{
    if(event.target.id==='folder-select'||event.target.id==='account-select')show(false);
  });
  const search=document.getElementById('search');
  search?.addEventListener('keydown',event=>{if(mounted&&event.key==='Enter')show(false);});
  new MutationObserver(updateInbox).observe(inbox,{attributes:true,attributeFilter:['hidden']});
  new MutationObserver(()=>{if(mounted&&app.hidden)show(false);}).observe(app,{attributes:true,attributeFilter:['hidden']});
  media.addEventListener('change',adapt);
  adapt();
})();
