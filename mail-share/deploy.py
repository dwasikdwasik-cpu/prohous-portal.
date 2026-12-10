"""Deploy on the ProHouse VPS. Keep the existing mail server, data and panel configuration."""
import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from install import changes, MODIFIED

root = Path(sys.argv[1] if len(sys.argv)>1 else '/opt/prohouse-poczta').resolve()
def run(*args, cwd=root):
    return subprocess.check_output(args,cwd=cwd)
def docker(*args):
    return run('docker',*args).decode().strip()

def deploy():
    edits = changes(root)
    container = docker('compose','ps','-q','panel')
    if not container: raise RuntimeError('Usługa panel nie jest uruchomiona.')
    for name in MODIFIED if edits else MODIFIED + ['public/file-share.js','public/file-share.css']:
        if run('docker','exec',container,'cat','/app/'+name)!=(root/name).read_bytes():
            raise RuntimeError('Kod kontenera różni się od katalogu VPS: '+name)
    if not edits:
        print('Zweryfikowano aktualną wersję.')
        return
    original = docker('inspect','-f','{{.Image}}',container)
    target = docker('inspect','-f','{{.Config.Image}}',container)
    if '@' in target or target.startswith('sha256:') or docker('image','inspect','-f','{{.Id}}',target) != original:
        raise RuntimeError('Sprawdź wersję obrazu panelu.')
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    active = 'prohouse-file-share:'+stamp
    backup = root.parent/('prohouse-share-backup-'+stamp)
    backup.mkdir(mode=0o700)
    for name in MODIFIED:
        (backup/name).parent.mkdir(exist_ok=True,parents=True)
        shutil.copy2(root/name,backup/name)
    docker('tag',original,'prohouse-share-before:'+stamp)
    applied = []
    activated = False
    with tempfile.TemporaryDirectory(dir=root) as work:
        stage = Path(work)
        lines = ['FROM prohouse-share-before:'+stamp]
        for name, value in edits.items():
            dest=stage/name
            dest.parent.mkdir(exist_ok=True,parents=True)
            dest.write_text(value)
            dest.chmod(0o644)
            lines.append('COPY --chown=node:node '+name+' /app/'+name)
        for name in edits:
            if name.endswith(('.mjs','.js')): lines.append('RUN node --check /app/'+name)
        (stage/'Dockerfile').write_text('\n'.join(lines)+'\n')
        run('docker','build','--pull=false','-t',active,'.',cwd=stage)
        try:
            for name in edits:
                os.replace(stage/name,root/name)
                applied.append(name)
            docker('tag',active,target)
            activated=True
            docker('compose','up','-d','--no-deps','--no-build','panel')
            for n in range(25):
                try:
                    for name in ('public/index.html','public/polish-mail.js','public/transfer-ui.js','public/file-share.js','public/file-share.css'):
                        route = '/' if name.endswith('index.html') else '/'+Path(name).name
                        with urllib.request.urlopen('http://127.0.0.1:3085'+route,timeout=4) as resp:
                            if resp.read()!=(root/name).read_bytes(): raise OSError('Różnica w '+name)
                    break
                except OSError:
                    if n==24: raise
                    time.sleep(1)
        except BaseException:
            for name in reversed(applied):
                if (backup/name).exists(): shutil.copy2(backup/name,root/name)
                else: (root/name).unlink(missing_ok=True)
            if activated:
                docker('tag',original,target)
                docker('compose','up','-d','--no-deps','--no-build','panel')
            raise
    print('Wdrożenie zweryfikowane. Kopia poprzedniego kodu:',backup)

if __name__=='__main__':
    with (root/'.prohouse-file-share.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        deploy()
