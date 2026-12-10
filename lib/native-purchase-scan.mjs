import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {mkdtemp,writeFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {previewType} from './document-preview.mjs';
import {finishScan, purchaseDetails} from './purchase-text.mjs';

const exec=promisify(execFile);
const MAX_BYTES=25*1024*1024;
let active=0;
async function command(name,args,timeout=45000) {
  const {stdout}=await exec(name,args,{encoding:'utf8',timeout,killSignal:'SIGKILL',maxBuffer:8*1024*1024,
    env:{...process.env,LC_ALL:'C',OMP_THREAD_LIMIT:'1'}});
  return stdout;
}
async function recognise(image, mode) {
  return (await command('tesseract',[image,'stdout','-l','pol','--psm',mode,'-c','preserve_interword_spaces=1'],60000)).trimEnd();
}
function score(text) {
  const d=purchaseDetails(text);
  return [d.number,d.issue,d.gross,d.seller.name,d.net,d.vat].filter(v=>v!=null).length*100+Math.min(text.trim().length,2000)/100;
}
async function scanImage(image) {
  const first=await recognise(image,'6');
  const p=finishScan([{text:first,digital:false}]).parsed;
  if (p.invoice_number && p.gross_amount!=null && p.invoice_date && p.supplier) return {text:first,extra:''};
  const second=await recognise(image,'1');
  return score(second)>score(first)?{text:second,extra:first}:{text:first,extra:second};
}
export async function scanPurchase(bytes,category='faktury') {
  if(!bytes.length||bytes.length>MAX_BYTES) throw Error('Plik przekracza limit odczytu lub jest pusty.');
  const type=await previewType(new Blob([bytes.subarray(0,16)]));
  if(!type) throw Error('Odczyt wymaga dokumentu PDF lub obrazu JPG, PNG, GIF albo WebP.');
  if(active>=2) throw Error('Serwer czyta inne dokumenty. Ponów odczyt.');
  active++;
  let dir;
  try {
    dir=await mkdtemp(join(tmpdir(),'prohouse-ocr-'));
    const input=join(dir,'input');await writeFile(input,bytes,{mode:0o600});
    const pages=[];
    if(type==='application/pdf') {
      const info=await command('pdfinfo',[input]);
      const count=Number(info.match(/^Pages:\s+(\d+)/m)?.[1]);
      if(!count||count>150) throw Error('Sprawdź, czy PDF można otworzyć i czy zawiera do 150 stron.');
      const [layout,images]=await Promise.all([command('pdftotext',['-layout','-enc','UTF-8',input,'-']),command('pdfimages',['-list',input])]);
      const digital=layout.split('\f'), scanned=new Set();
      for(const row of images.split('\n')) {
        const c=row.trim().split(/\s+/);
        if(c[2]==='image' && Number(c[3])>=300 && Number(c[4])>=300)scanned.add(Number(c[0]));
      }
      for(let page=1;page<=count;page++) {
        const text=(digital[page-1]||'').trimEnd();
        if(text.replace(/\s/g,'').length>=40&&!scanned.has(page)){pages.push({text,digital:true});continue;}
        const base=join(dir,'page');
        let ocr='',other='';
        try{
          await command('pdftoppm',['-f',String(page),'-l',String(page),'-singlefile','-scale-to','2650','-gray','-png',input,base]);
          const imageRead=await scanImage(base+'.png');ocr=imageRead.text;other=imageRead.extra;
        }catch{pages.push({text,digital:!!text,warning:'Nie udało się odczytać obrazu.'});continue;}
        if(!text.trim() || text.replace(/\s/g,'').length<40) pages.push({text:[ocr,text].filter(Boolean).join('\n'),extra:other,digital:false,warning:ocr.trim().length<12?'Brak czytelnej treści.':null});
        else {
          // A PDF may have a text header and an image of the whole receipt underneath.
          const primary=score(ocr)>score(text)&&text.trim().length<ocr.trim().length/2?ocr:text;
          const extra=primary===ocr?text:ocr;
          pages.push({text:primary,digital:primary===text,extra,warning:!ocr?'Nie odczytano warstwy obrazu.':null});
        }
      }
    } else {
      const {text,extra}=await scanImage(input);
      pages.push({text,extra,digital:false,warning:text.length<12?'Brak czytelnej treści.':null});
    }
    const result=finishScan(pages,category);
    const extra=pages.flatMap((p,i)=>p.extra?.trim()?[{page:i+1,text:p.extra}]:[]);
    if(extra.length) result.scan.additional=extra;
    if(!result.scan.text.trim())throw Error('Nie rozpoznano tekstu. Sprawdź jakość zdjęcia lub skanu.');
    return result;
  } finally {active--;if(dir) await rm(dir,{recursive:true,force:true});}
}
