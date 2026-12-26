// A registration double exercises the real Node-to-Python pipe without touching a DSH profile.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { Script } from 'node:vm'
import { apply } from '../bundle/index.js'

assert.ok(process.env.SCANFOLIO_HOME, 'Point SCANFOLIO_HOME at the isolated engine installation first')
const registry = new Map()
apply({tools:{register(tool) {
  assert.equal(tool.parameters.additionalProperties, false)
  assert.ok(!registry.has(tool.name))
  registry.set(tool.name, tool)
}}})
assert.equal(registry.size, 18)
for (const name of ['scan_tag','scan_coverage','scan_reindex','scan_export']) assert.ok(registry.has(name))
for (const key of ['scan_prepare', 'scan_batch']) {
  const params = registry.get(key).parameters.properties
  assert.ok(params.ocr_lang && params.text_mode && !params.auto_index && !params.allowed_roots)
}
assert.ok(registry.get('scan_backup').parameters.properties.jobs)
assert.ok(!registry.get('scan_backup').parameters.properties.backup_dir)
const invoke = (tool, args = {}) => registry.get(tool).execute(args, {})
const doctor = await invoke('scan_doctor')
assert.equal(doctor.version, '2.2.1')
const summary = await invoke('scan_queue_status')
const ready = await invoke('scan_list', {state:'ready'})
assert.equal(ready.matched_count, summary.summary.ready)
await assert.rejects(invoke('scan_prepare', {files:['rejected.djvu']}), /djvu/)
const review = await readFile(new URL('../engine/review.html',import.meta.url), 'utf8')
new Script(review.match(/<script>([\s\S]+?)<\/script>/)[1])
console.log('PASS 18 tool registrations (mock host), Python JSON bridge, queue, filter, DjVu error, review syntax')
