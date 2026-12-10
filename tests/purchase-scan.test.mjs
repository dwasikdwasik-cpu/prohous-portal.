import test from 'node:test';
import assert from 'node:assert/strict';
import {finishScan,matchesPurchase} from '../lib/purchase-text.mjs';

const read = text => finishScan([{text,digital:false}]);
const invoice='Faktura VAT nr TEST/12/2026\nData wystawienia: 10.12.2026\nSprzedawca: Sklep Przykład\nNIP: 0000000000\nNabywca: Firma Testowa\nNIP: 1111111111\nRazem netto: 100,00\nKwota VAT: 23,00\nDo zapłaty: 123,00 PLN';
const fixtures=[
  ['VAT, etykiety w wierszach',invoice,'TEST/12/2026','2026-12-10',123],
  ['nagłówki i wartości w dwóch kolumnach','Faktura VAT\nNumer:          Data wystawienia:\n12/12/2026      2026-12-10\nRazem netto: 100,00\nKwota VAT: 23,00\nDo zapłaty: 123,00 PLN','12/12/2026','2026-12-10',123],
  ['proforma z numerem w drugiej kolumnie','Sprzedawca            Faktura Pro Forma\nFirma Testowa         nr FPF./12/12/2026/WRO\nNIP: 0000000000       Data wystawienia:       2026-12-10\nRazem:    100,00    23,00    123,00 PLN','FPF./12/12/2026/WRO','2026-12-10',123],
  ['KSeF, numer osobno','Faktura VAT\nNumer faktury\nAA/123\nNumer KSeF\n0000000000-20261210-ABCDEF123456-AB\nData wystawienia: 2026-12-10\nKwota należności ogółem: 123,00 PLN','AA/123','2026-12-10',123],
  ['paragon z numerem i sumą','Sklep Przykład\nNIP 0000000000\nPARAGON FISKALNY\nNr paragonu: 001234\nFarba 1 x 12,30\nSUMA PLN 12,30\n10.12.2026 10:30','001234','2026-12-10',12.3],
  ['paragon uproszczony z NIP nabywcy','Sklep Przykład\nNIP 0000000000\nPARAGON FISKALNY\nFarba 1 x 12,30\nSUMA PLN 12,30\n000015/0040 #10\nNIP nabywcy: 1111111111\n2026-12-10 10:30','000015/0040','2026-12-10',12.3],
  ['paragon z RAZEM i płatnością kartą','Sklep Przykład\nPARAGON FISKALNY\nParagon nr 001234\nKlej 1 x 12,30\nRAZEM 12,30\nKARTA 12,30\n2026-12-10','001234','2026-12-10',12.3],
  ['faktura ze stopką podpisu',invoice+'\nPodpis osoby wystawiającej\nJan Testowy','TEST/12/2026','2026-12-10',123],
  ['faktura walutowa',invoice.replace('PLN','EUR'),'TEST/12/2026','2026-12-10',123],
  ['korekta',invoice+'\nFaktura korygująca','TEST/12/2026','2026-12-10',123]
];
for(const [name,text,number,date,gross] of fixtures)test(name,()=>{
 const {parsed}=read(text);assert.equal(parsed.invoice_number,number);assert.equal(parsed.invoice_date,date);assert.equal(parsed.gross_amount,gross);
 if(/paragon|korekta|walutowa|proforma/i.test(name))assert.equal(parsed.auto_book,false);
});
test('szukanie pozycji, NIP bez separatorów i diakrytyków',()=>{
 const {scan}=read(invoice+'\nKlej do płytek 25 kg');
 assert.ok(matchesPurchase({purchase_scan:scan},'klej plytek'));
 assert.ok(matchesPurchase({purchase_scan:scan},'000-000-00-00'));
 assert.ok(!matchesPurchase({purchase_scan:scan},'klej',false));
 assert.equal(scan.details.seller.name,'Sklep Przykład');
});
test('pełna treść z każdej strony, w tym z pozycji na końcu',()=>{
 const {scan}=finishScan([{text:invoice,digital:true},{text:'Pozycje faktury\nTynk strukturalny 2 x 50,00',digital:false}]);
 assert.equal(scan.pages,2);assert.ok(matchesPurchase({purchase_scan:scan},'tynk strukturalny'));
});
test('brak kwoty i rozbieżne sumy kierują do sprawdzenia',()=>{
 for(const t of ['PARAGON FISKALNY\nNIP nabywcy 1111111111',invoice+'\nDo zapłaty: 999,00 PLN']){
   const {parsed}=read(t);assert.equal(parsed.gross_amount,null);assert.equal(parsed.auto_book,false);
 }
});
