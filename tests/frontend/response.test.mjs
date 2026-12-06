import test from 'node:test';
import assert from 'node:assert/strict';
import { readJsonResponse, validateCheckinResult } from '../../frontend/response.js';

test('a truncated successful HTTP response remains an unknown outcome', async () => {
  const response = new Response('{"status":"accepted",', { status:200, headers:{'Content-Type':'application/json'} });
  await assert.rejects(readJsonResponse(response), /outcome is unknown/);
});

test('missing or unrecognised scan status cannot be displayed as a rejection or admission', () => {
  for (const data of [null, {}, [], 'accepted', {detail:'Reply interrupted'}, {status:'unexpected'}, {status:'ACCEPTED'}]) {
    assert.throws(()=>validateCheckinResult(data), /outcome is unknown/);
  }
});

test('recognised check-in results retain original operator and timestamp without substitution', async () => {
  const original = {status:'duplicate',checkedInBy:'Original Operator',checkedInAt:'2026-12-12T10:03:20+02:00'};
  const response = new Response(JSON.stringify(original), {status:200});
  assert.deepEqual(validateCheckinResult(await readJsonResponse(response)), original);
  for (const status of ['accepted','duplicate','invalid','not_confirmed','expired']) {
    assert.equal(validateCheckinResult({status}).status, status);
  }
});
