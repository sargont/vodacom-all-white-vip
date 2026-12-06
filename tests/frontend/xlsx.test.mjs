import test from 'node:test';
import assert from 'node:assert/strict';
import { File } from 'node:buffer';
import { DOMParser } from 'linkedom';
import { zipSync, strToU8 } from 'fflate';
import { readSpreadsheet } from '../../frontend/importer.js';

// The same standard DOMParser API used by browsers, supplied by a development-
// only DOM implementation. Parsing, ZIP handling and mapping are not mocked.
globalThis.DOMParser = DOMParser;

const workbook = '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="VIP Guests" sheetId="1" r:id="rId1"/></sheets></workbook>';
const relations = '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>';
const packageRelations = '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>';
const contentTypes = '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>';
const worksheet = body => `<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>${body}</sheetData></worksheet>`;
const inline = (ref, value) => `<c r="${ref}" t="inlineStr"><is><t>${value}</t></is></c>`;

function xlsx(sheet, extra = {}) {
  const archive = {
    '[Content_Types].xml':strToU8(contentTypes),
    '_rels/.rels':strToU8(packageRelations),
    'xl/workbook.xml':strToU8(workbook),
    'xl/_rels/workbook.xml.rels':strToU8(relations),
    'xl/worksheets/sheet1.xml':strToU8(worksheet(sheet)),
    ...extra,
  };
  return new File([zipSync(archive)], 'actual-guests.xlsx', {type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
}

test('real XLSX ZIP imports inline strings, numeric mobile cells and reordered optional company column', async () => {
  const file=xlsx(
    `<row r="1">${inline('A1','Mobile Number')}${inline('B1','Company')}${inline('C1','Full Name')}</row>`+
    `<row r="2"><c r="A2"><v>50000001</v></c>${inline('B2','Example &amp; Co')}${inline('C2','Demo Guest One')}</row>`+
    `<row r="3"><c r="A3"><v>50000002</v></c>${inline('C3','Demo Guest Two')}</row>`
  );
  assert.ok(file.size>500,'fixture is a complete ZIP/OOXML workbook');
  assert.deepEqual(await readSpreadsheet(file),[
    {name:'Demo Guest One',phone:'50000001',company:'Example & Co'},
    {name:'Demo Guest Two',phone:'50000002',company:''},
  ]);
});

test('XLSX shared strings and formula cached values are treated only as inert cell values', async () => {
  const shared = '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="3" uniqueCount="3"><si><t>Name</t></si><si><t>Phone</t></si><si><t>Demo Formula Guest</t></si></sst>';
  const file=xlsx(
    '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'+
    '<row r="2"><c r="A2" t="s"><f>HYPERLINK("https://invalid.example/do-not-open","Demo Formula Guest")</f><v>2</v></c><c r="B2"><f>50000000+3</f><v>50000003</v></c></row>'+
    `<row r="3">${inline('A3','Demo No Cache')}<c r="B3"><f>50000000+4</f></c></row>`,
    {'xl/sharedStrings.xml':strToU8(shared)},
  );
  assert.deepEqual(await readSpreadsheet(file),[
    {name:'Demo Formula Guest',phone:'50000003',company:''},
    {name:'Demo No Cache',phone:'',company:''},
  ]);
});

test('a highly compressed XLSX with excessive expanded size is rejected before XML parsing', async () => {
  const oversized = new Uint8Array(16*1024*1024+1);
  oversized.fill(32);
  const file=xlsx(`<row r="1">${inline('A1','Name')}${inline('B1','Phone')}</row>`, {'xl/sharedStrings.xml':oversized});
  assert.ok(file.size<3*1024*1024,'compressed archive passes the upload-size limit');
  await assert.rejects(readSpreadsheet(file),/expanded spreadsheet is too large/);
});
