import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = resolve(process.argv[2]);
const plugin = await import(pathToFileURL(resolve(root, 'host/dsh.mjs')).href);
assert.deepEqual(plugin.inject, ['skills']);
const definitions = [];
plugin.apply({ skills: { register: definition => definitions.push(definition) } });
assert.deepEqual(definitions.map(d => d.name), [
  'jianwei-expectations',
  'jianwei-tape',
  'jianwei-selection',
  'jianwei-valuation',
  'jianwei-timing',
  'jianwei-trade',
  'jianwei-setup',
]);
for (const definition of definitions) {
  const source = readFileSync(definition.path, 'utf8');
  assert.equal(definition.description, source.match(/^description: (.+)$/m)[1]);
  assert.equal(definition.content, source.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, '').trim());
  assert.equal(definition.resourceBase.path, dirname(definition.path));
  assert.deepEqual(definition.invocation, { modelInvocable: true, userInvocable: true });
  assert.equal(definition.source, 'bundled');
}
console.log('PASS: DSH registration contract, names, original bodies and resource paths (no host/model session run).');
