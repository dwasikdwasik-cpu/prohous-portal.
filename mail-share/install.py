"""Install the sharing controls into an existing mail panel. Only patches named UI and file routes."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent
ASSETS = ['file-share.js', 'file-share.css']
MODIFIED = ['public/index.html', 'public/polish-mail.js', 'public/transfer-ui.js', 'large-files.mjs']

def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'Nie rozpoznano wersji panelu przy fragmencie {old[:85]!r}.')
    return text.replace(old, new, 1)

def changes(root):
    index, polish, transfers, server = [(root / f).read_text() for f in MODIFIED]
    if '/file-share.js' in index:
        if all((root/'public'/name).is_file() and (root/'public'/name).read_bytes() == (KIT/name).read_bytes() for name in ASSETS) and 'proHouseShareArchive' in polish and 'data-ph-transfer' in transfers and 'get(\'/api/transfers/:id/files/:file/content\'' in server:
            return {}
        raise ValueError('Panel zawiera inną wersję funkcji udostępniania.')
    for name in ASSETS:
        if (root/'public'/name).exists():
            raise ValueError(f'Plik {name} już istnieje.')
    index = once(index, '</head>', '<link rel="stylesheet" href="/file-share.css"><script defer src="/file-share.js"></script></head>')
    # Bust existing UI script caches without reordering their dependencies.
    import re
    for name in ['polish-mail', 'transfer-ui']:
        index, changed = re.subn(r'(/'+name+r'\.js)(?:\?[^"]*)?"', r'\1?v=share-20261210"', index)
        if changed != 1: raise ValueError('Brak odwołania do '+name)
    polish = once(polish, '  let building=false;', '''  const shareZip=document.createElement('button');
  shareZip.type='button';
  shareZip.className='secondary';
  shareZip.textContent='Udostępnij załączniki (ZIP)';
  zipButton.after(shareZip);
  let building=false;''')
    polish = once(polish, 'zipButton.disabled=!n||building||!!state.bulkBusy;',
                  'zipButton.disabled=!n||building||!!state.bulkBusy;shareZip.disabled=zipButton.disabled;')
    polish = once(polish,'zipButton.onclick=()=>action(async()=>{','const exportFiles=(share)=>action(async()=>{')
    polish = once(polish,'progress.append(a);a.click();return;', '''progress.append(a);
          if(share && window.proHouseShareArchive)window.proHouseShareArchive(a);else a.click();
          return;''')
    polish = once(polish,'  renderSelection();\n})();', '''  zipButton.onclick=()=>exportFiles(false);
  shareZip.onclick=()=>exportFiles(true);
  renderSelection();
})();''')
    needle = "${x.status==='ready'?'gotowy':'niedokończony'}</li>"
    link = '''${x.status==='ready'&&!f.deleted&&!f.blocked?` <a data-ph-transfer data-ph-name="${esc(x.name)}" href="/api/transfers/${encodeURIComponent(f.id)}/files/${encodeURIComponent(x.id)}/content?account=${encodeURIComponent(f.account)}" download>Pobierz</a>`:''}'''
    transfers = once(transfers, needle, needle.replace('</li>', link+'</li>'))
    route = """ app.get('/api/transfers/:id/files/:file/content',session,(req,res)=>{
   const f=owned(req,req.params.id);
   usable(f);
   const item=files(f.id).find(x=>x.id===req.params.file && x.status==='ready');
   if(!item) throw fail('Plik nie jest dostępny.',404);
   res.set({'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'});
   res.type('application/octet-stream').attachment(item.name);
   createReadStream(path.join(root,item.id)).on('error',()=>res.destroy()).pipe(res);
 });
"""
    marker = " app.get('/api/transfers/:id/files/:file/status'"
    server = once(server, marker, route+marker)
    result = dict(zip(MODIFIED, (index,polish,transfers,server)))
    result.update({'public/'+f:(KIT/f).read_text() for f in ASSETS})
    return result

def install(root):
    edits = changes(root)
    with tempfile.TemporaryDirectory(dir=root) as work:
        stage = Path(work)
        applied = []
        try:
            for name, value in edits.items():
                target = root/name
                dest = stage/name
                dest.parent.mkdir(exist_ok=True, parents=True)
                dest.write_text(value)
                if target.exists():
                    shutil.copy2(target, str(dest)+'.before')
                    shutil.copymode(target, dest)
                else:
                    dest.chmod(0o644)
            for name in edits:
                os.replace(stage/name, root/name)
                applied.append(name)
        except BaseException:
            for name in reversed(applied):
                before=Path(str(stage/name)+'.before')
                if before.exists(): os.replace(before,root/name)
                else: (root/name).unlink(missing_ok=True)
            raise
    return list(edits)

if __name__ == '__main__':
    print('Zaktualizowane pliki:', ', '.join(install(Path(sys.argv[1]).resolve())) or 'wersja aktualna')
