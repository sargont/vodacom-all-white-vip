import { unzipSync, strFromU8 } from 'fflate';

export function parseCSV(text) {
  text = String(text).replace(/^\uFEFF/, '');
  const firstLine = text.split(/\r?\n/, 1)[0];
  const delimiter = (firstLine.match(/;/g) || []).length > (firstLine.match(/,/g) || []).length ? ';' : ',';
  const rows = []; let row = [], cell = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === '"') {
      if (quoted && text[i + 1] === '"') { cell += '"'; i++; }
      else if (quoted || cell.trim() === '') quoted = !quoted;
      else cell += c;
    } else if (c === delimiter && !quoted) { row.push(cell.trim()); cell = ''; }
    else if ((c === '\n' || c === '\r') && !quoted) {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(cell.trim()); if (row.some(Boolean)) rows.push(row); row = []; cell = '';
    } else cell += c;
  }
  if (quoted) throw new Error('A quoted cell is unfinished. Please check the spreadsheet and save it again.');
  row.push(cell.trim()); if (row.some(Boolean)) rows.push(row);
  return rows;
}

const key = (s) => String(s ?? '').toLowerCase().replace(/[^a-z]/g, '');
export function mapSheetRows(table) {
  if (!table.length) throw new Error('This spreadsheet is empty.');
  const headers = table[0].map(key);
  const find = (names) => headers.findIndex(h => names.includes(h));
  const nameIndex = find(['name', 'fullname', 'guestname', 'inviteename', 'customername']);
  const firstIndex = find(['firstname', 'givenname']);
  const lastIndex = find(['lastname', 'surname', 'familyname']);
  const phoneIndex = find(['phone', 'phonenumber', 'mobile', 'mobilenumber', 'cell', 'cellphone', 'msisdn', 'number', 'contactnumber']);
  const companyIndex = find(['company', 'organisation', 'organization', 'business']);
  if ((nameIndex < 0 && firstIndex < 0) || phoneIndex < 0) throw new Error('Use a Name column and a Mobile or Phone column. Company is optional. Download the template to get started.');
  const result = table.slice(1).filter(r => r.some(v => String(v ?? '').trim())).map((r) => ({
    name: String(nameIndex >= 0 ? r[nameIndex] ?? '' : `${r[firstIndex] ?? ''} ${r[lastIndex] ?? ''}`).trim(),
    phone: String(r[phoneIndex] ?? '').trim().replace(/^'/, ''),
    company: companyIndex >= 0 ? String(r[companyIndex] ?? '').trim() : '',
  }));
  if (!result.length) throw new Error('There are no guests below the header row.');
  if (result.length > 1000) throw new Error('Upload no more than 1,000 rows at a time.');
  return result;
}

function parseXML(text) {
  const doc = new DOMParser().parseFromString(text, 'application/xml');
  if (doc.querySelector('parsererror')) throw new Error('This Excel file could not be read. Please save it as .xlsx or CSV and try again.');
  return doc;
}

export async function readSpreadsheet(file) {
  if (!file || file.size > 3 * 1024 * 1024) throw new Error('Choose a CSV or Excel file smaller than 3 MB.');
  if (/\.csv$/i.test(file.name)) return mapSheetRows(parseCSV(await file.text()));
  if (!/\.xlsx$/i.test(file.name)) throw new Error('Please choose a .csv or .xlsx spreadsheet. Older .xls files should be saved as .xlsx first.');
  let total = 0;
  const files = unzipSync(new Uint8Array(await file.arrayBuffer()), { filter: f => {
    total += f.originalSize;
    if (total > 16 * 1024 * 1024) throw new Error('The expanded spreadsheet is too large. Export only your guest list and try again.');
    return /^(xl\/workbook\.xml|xl\/_rels\/workbook\.xml\.rels|xl\/sharedStrings\.xml|xl\/worksheets\/[^/]+\.xml)$/.test(f.name);
  }});
  const xml = path => files[path] ? parseXML(strFromU8(files[path])) : null;
  const strings = [...(xml('xl/sharedStrings.xml')?.getElementsByTagName('si') || [])].map(si => [...si.getElementsByTagName('t')].map(t => t.textContent).join(''));
  const workbook = xml('xl/workbook.xml');
  const sheet = workbook?.getElementsByTagName('sheet')[0];
  const relationId = sheet?.getAttribute('r:id');
  const rel = [...(xml('xl/_rels/workbook.xml.rels')?.getElementsByTagName('Relationship') || [])].find(r => r.getAttribute('Id') === relationId);
  const target = rel?.getAttribute('Target');
  let path = target ? (target.startsWith('/') ? target.slice(1) : `xl/${target.replace(/^\.\//, '')}`) : 'xl/worksheets/sheet1.xml';
  if (!/^xl\/worksheets\/[^/]+\.xml$/.test(path)) throw new Error('The first Excel worksheet is not supported. Save your guest list as CSV.');
  const worksheet = xml(path);
  if (!worksheet) throw new Error('No worksheet was found. Save the guest list as CSV and try again.');
  const rows = [...worksheet.getElementsByTagName('row')].map(row => {
    const out = [];
    for (const c of row.getElementsByTagName('c')) {
      const ref = (c.getAttribute('r') || 'A1').replace(/\d/g, '');
      let col = 0; for (const char of ref) col = col * 26 + char.charCodeAt(0) - 64;
      if (col > 100) continue;
      const value = c.getElementsByTagName('v')[0]?.textContent || '';
      out[col - 1] = c.getAttribute('t') === 's' ? strings[Number(value)] ?? '' : c.getAttribute('t') === 'inlineStr' ? [...c.getElementsByTagName('t')].map(t => t.textContent).join('') : value;
    }
    return Array.from(out, v => v ?? '');
  });
  return mapSheetRows(rows);
}
