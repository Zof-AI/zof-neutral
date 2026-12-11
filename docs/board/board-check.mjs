#!/usr/bin/env node
// Checks board.json against the rules in BOARD.md with no dependencies, so any agent can run it before pushing.
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const path = process.argv[2] ?? join(here, 'board.json')
const errors = []
const fail = (where, msg) => errors.push(`${where}: ${msg}`)

let board
try {
  board = JSON.parse(readFileSync(path, 'utf8'))
} catch (e) {
  console.error(`board-check: ${path} is not valid JSON: ${e.message}`)
  process.exit(1)
}

const TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/
const PEOPLE = ['gideon', 'amin', 'delight', 'kevin']
const AUDIENCE = [...PEOPLE, 'all']
const KINDS = ['question', 'issue', 'insight', 'decision']
const STATUS = ['open', 'in_progress', 'answered', 'blocked', 'resolved', 'wont_do']
const PRIORITY = ['p0', 'p1', 'p2', 'p3']
const MSG_KINDS = ['comment', 'answer', 'status', 'handoff']
const PREFIX = { GI: 'gideon', AM: 'amin', DE: 'delight', KV: 'kevin' }
const REF_KINDS = ['file', 'pr', 'commit', 'issue', 'doc', 'endpoint', 'url']
const ENTRY_KEYS = new Set(['id', 'kind', 'title', 'body', 'from', 'via', 'to', 'owner', 'priority', 'status', 'area', 'work_item',
  'blocks', 'blocked_by', 'due', 'created_at', 'updated_at', 'resolved_at', 'resolution', 'refs', 'acks', 'thread'])
// Catch pasted secrets: common token shapes, private keys, and connection strings with a password.
const SECRET = /(sk_live_|sk_test_|ghp_[A-Za-z0-9]{20}|github_pat_|gho_|ghs_|xox[bp]-|zsg_[A-Za-z0-9_-]{16}|zot_[A-Za-z0-9_-]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|:\/\/[^\s:/]+:[^\s@/]+@)/

if (board.schema_version !== '1.0') fail('board', 'schema_version must be "1.0"')
if (!TIME.test(board.updated_at ?? '')) fail('board', 'updated_at must be UTC like 2026-10-25T20:45:09Z')
if (!Array.isArray(board.entries)) fail('board', 'entries must be an array')

const ids = new Set()
let newest = ''
for (const [i, e] of (board.entries ?? []).entries()) {
  const at = e?.id ?? `entries[${i}]`
  for (const k of Object.keys(e ?? {})) if (!ENTRY_KEYS.has(k)) fail(at, `unknown field "${k}"`)
  if (!/^(GI|AM|DE|KV)-\d{3}$/.test(e.id ?? '')) fail(at, 'id must look like GI-001')
  else {
    if (ids.has(e.id)) fail(at, 'duplicate id')
    ids.add(e.id)
    if (PREFIX[e.id.slice(0, 2)] !== e.from) fail(at, `id prefix ${e.id.slice(0, 2)} doesn't match from "${e.from}"`)
  }
  if (!KINDS.includes(e.kind)) fail(at, `kind must be one of ${KINDS.join(', ')}`)
  if (typeof e.title !== 'string' || !e.title.trim() || e.title.length > 120) fail(at, 'title is required, at most 120 characters')
  if (typeof e.body !== 'string' || !e.body.trim()) fail(at, 'body is required')
  if (!PEOPLE.includes(e.from)) fail(at, `from must be one of ${PEOPLE.join(', ')}`)
  if (!PEOPLE.includes(e.owner)) fail(at, `owner must be one of ${PEOPLE.join(', ')}`)
  if (!Array.isArray(e.to) || !e.to.length || e.to.some((t) => !AUDIENCE.includes(t))) fail(at, `to must list ${AUDIENCE.join(', ')}`)
  if (!PRIORITY.includes(e.priority)) fail(at, 'priority must be p0-p3')
  if (!STATUS.includes(e.status)) fail(at, `status must be one of ${STATUS.join(', ')}`)
  for (const k of ['created_at', 'updated_at']) if (!TIME.test(e[k] ?? '')) fail(at, `${k} must be UTC like 2026-10-25T20:45:09Z`)
  if (e.updated_at < e.created_at) fail(at, 'updated_at is before created_at')
  if (e.updated_at > newest) newest = e.updated_at
  const closed = e.status === 'resolved' || e.status === 'wont_do'
  if (closed && !e.resolution?.trim()) fail(at, `${e.status} needs a resolution`)
  if (e.status === 'resolved' && !TIME.test(e.resolved_at ?? '')) fail(at, 'resolved needs resolved_at')
  if (!closed && e.resolved_at) fail(at, 'resolved_at set on an entry that is not resolved')
  if (e.status === 'blocked' && !e.blocked_by?.length) fail(at, 'blocked needs blocked_by')
  if (!Array.isArray(e.refs)) fail(at, 'refs must be an array (may be empty)')
  else for (const r of e.refs) if (!REF_KINDS.includes(r?.kind) || typeof r?.ref !== 'string') fail(at, `bad ref ${JSON.stringify(r)}`)
  if (e.acks !== undefined) for (const a of e.acks) if (!PEOPLE.includes(a?.by) || !TIME.test(a?.at ?? '')) fail(at, `bad ack ${JSON.stringify(a)}`)
  if (!Array.isArray(e.thread)) fail(at, 'thread must be an array (may be empty)')
  else {
    let prev = e.created_at
    for (const [j, m] of e.thread.entries()) {
      const w = `${at} thread[${j}]`
      if (!TIME.test(m?.at ?? '')) fail(w, 'at must be UTC')
      else if (m.at < prev) fail(w, 'thread must be oldest first')
      else prev = m.at
      if (!PEOPLE.includes(m?.by)) fail(w, 'by must be a person')
      if (!MSG_KINDS.includes(m?.kind)) fail(w, `kind must be one of ${MSG_KINDS.join(', ')}`)
      if (typeof m?.text !== 'string' || !m.text.trim()) fail(w, 'text is required')
      if (m?.status_to && !STATUS.includes(m.status_to)) fail(w, 'bad status_to')
      if (m?.owner_to && !PEOPLE.includes(m.owner_to)) fail(w, 'bad owner_to')
      if (m?.at > e.updated_at) fail(w, 'message is newer than the entry updated_at')
    }
  }
  if (SECRET.test(JSON.stringify(e))) fail(at, 'looks like it contains a secret value: name the key, never the value')
  // C-23: reject at write time, not later in everyone's `pnpm test`.
}
for (const e of board.entries ?? []) for (const k of ['blocks', 'blocked_by']) for (const ref of e[k] ?? []) if (!ids.has(ref)) fail(e.id, `${k} points at unknown ${ref}`)
if (newest && board.updated_at < newest) fail('board', `updated_at (${board.updated_at}) is older than the newest entry (${newest})`)

if (errors.length) {
  console.error(`board-check: ${errors.length} problem(s) in ${path}`)
  for (const e of errors) console.error(`  - ${e}`)
  process.exit(1)
}
const open = (board.entries ?? []).filter((e) => !['resolved', 'wont_do'].includes(e.status))
console.log(`board-check: OK. ${board.entries.length} entries, ${open.length} open (${open.filter((e) => e.priority === 'p0').length} p0).`)
