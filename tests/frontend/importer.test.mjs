import test from 'node:test';
import assert from 'node:assert/strict';
import { parseCSV, mapSheetRows } from '../../frontend/importer.js';
import QRCode from 'qrcode';
import jsQR from 'jsqr';
import { PNG } from 'pngjs';

test('CSV accepts quoted names, embedded separators, BOM and CRLF', () => {
  const rows = mapSheetRows(parseCSV('\uFEFFName,Mobile,Company\r\n"Mokoena, Demo",+26650000001,"Example ""One"", Ltd"\r\n'));
  assert.deepEqual(rows, [{ name:'Mokoena, Demo',phone:'+26650000001',company:'Example "One", Ltd' }]);
});

test('Excel-style semicolon CSV and first/surname columns remain usable', () => {
  assert.deepEqual(mapSheetRows(parseCSV('First Name;Surname;MSISDN\nDemo;Guest;50000001')),
    [{name:'Demo Guest',phone:'50000001',company:''}]);
});

test('blank rows are ignored and empty/missing columns fail before submission', () => {
  assert.equal(mapSheetRows(parseCSV('Name,Phone\n,,\nSample Guest,50000001\n')).length,1);
  assert.throws(()=>mapSheetRows([['Company','Location'],['Demo','Maseru']]),/Name column/);
  assert.throws(()=>mapSheetRows([['Name','Mobile']]),/no guests/);
  assert.throws(()=>parseCSV('Name,Mobile\n"unfinished,50000001'),/unfinished/);
});

test('row limit is enforced before an API call', () => {
  assert.throws(()=>mapSheetRows([['Name','Mobile'],...Array.from({length:1001},(_,i)=>['Demo '+i,'50000001'])]),/1,000/);
});

test('the actual bundled QR generator round-trips a high-entropy pass through the scanner decoder', async () => {
  const payload='VAW1:06e9336cbf9764ed1234567890ABCDefghijklmnopQrStUvwx-yZ';
  const buffer=await QRCode.toBuffer(payload,{width:560,margin:4,errorCorrectionLevel:'M',color:{dark:'#171717',light:'#ffffff'}});
  const png=PNG.sync.read(buffer);
  const decoded=jsQR(new Uint8ClampedArray(png.data),png.width,png.height,{inversionAttempts:'attemptBoth'});
  assert.equal(decoded?.data,payload);
  assert.ok(!payload.includes('Demo Guest'));
});
