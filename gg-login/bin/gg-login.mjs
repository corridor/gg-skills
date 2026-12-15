#!/usr/bin/env node
// gg-login: runs GG Skills chats on this computer with the Claude Code and Codex CLIs you are already signed in to,
// so they use your own subscription. GG Skills' page talks to it on 127.0.0.1 only; nothing here listens beyond
// this machine, and nothing here holds or sends your CLI credentials.
import http from 'node:http';
import { spawn } from 'node:child_process';
import { constants } from 'node:fs';
import { access, lstat, mkdir, open, readdir, realpath, rm, stat, utimes, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { createInterface } from 'node:readline';

const VERSION = '0.1.0';
const port = Number(process.env.GG_LOGIN_PORT ?? 5180);
const origins = new Set([
  'https://ggskills.genguardx.ai',
  'http://localhost:5173',
  'http://127.0.0.1:5173',
  ...(process.env.GG_LOGIN_ORIGINS ?? '')
    .split(',')
    .map((o) => o.trim())
    .filter(Boolean),
]);
const root = path.join(tmpdir(), 'gg-login');
// The same caps GG Skills puts on a server sandbox's files.
const MAX_FILES = 100;
const MAX_FILE_BYTES = 25_000_000;
const MAX_TOTAL_BYTES = 100_000_000;
const SKIP_DIRS = new Set(['node_modules', '.git', '__pycache__', '.venv', '.claude', '.agents']);
const MAX_RUNS = 4;
const MAX_BODY = 20_000_000;
// A workspace nobody has used for this long is removed (a chat can't run longer than an hour).
const WORKSPACE_TTL_MS = 2 * 3600_000;
const KEY = /^[A-Za-z0-9-]{1,100}$/;
const MODEL = /^[A-Za-z0-9][\w.:@-]{0,127}$/;
const SESSION = /^[A-Za-z0-9_-]{1,128}$/;
const SKILL = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
// GG Skills' own sandbox has no internet; keep the comparison fair.
const CLAUDE_SETTINGS = JSON.stringify({
  sandbox: { enabled: true, autoAllowBashIfSandboxed: true, allowUnsandboxedCommands: false },
});
const SKILLS_DIR = { claude: ['.claude', 'skills'], codex: ['.agents', 'skills'] };

let running = 0;

function cliArgs(spec) {
  // The prompt always goes in on stdin, so no text from the page is ever a command-line argument.
  if (spec.cli === 'claude') {
    return [
      '-p',
      ...(spec.resume ? ['--resume', spec.resume] : []),
      '--output-format',
      'stream-json',
      '--verbose',
      '--include-partial-messages',
      '--model',
      spec.model,
      // file edits only inside the workspace; shell commands run in Claude Code's own sandbox
      '--permission-mode',
      'acceptEdits',
      '--settings',
      CLAUDE_SETTINGS,
      // your own settings, hooks and MCP servers stay out of it, so both sides of a blind test start equal
      '--setting-sources',
      'project',
      '--strict-mcp-config',
      '--disallowedTools',
      'WebFetch,WebSearch',
    ];
  }
  // never ask for approval (nobody is there to answer): a command the sandbox doesn't allow just fails
  const common = ['--json', '--skip-git-repo-check', '--ignore-user-config', '-c', 'approval_policy="never"', '-m', spec.model];
  return spec.resume
    ? ['exec', 'resume', spec.resume, ...common, '-c', 'sandbox_mode="workspace-write"', '-']
    : ['exec', ...common, '--sandbox', 'workspace-write', '-'];
}

async function which(name) {
  const exts = process.platform === 'win32' ? (process.env.PATHEXT ?? '.EXE;.CMD;.BAT').split(';') : [''];
  for (const dir of (process.env.PATH ?? '').split(path.delimiter)) {
    for (const ext of exts) {
      const full = path.join(dir, name + ext.toLowerCase());
      try {
        await access(full, constants.X_OK);
        return full;
      } catch {
        /* try the next one */
      }
    }
  }
  return null;
}

function capture(cmd, args) {
  return new Promise((resolve) => {
    const shell = process.platform === 'win32' && /\.(cmd|bat)$/i.test(cmd);
    const child = spawn(cmd, args, { shell, stdio: ['ignore', 'pipe', 'ignore'] });
    let out = '';
    child.stdout.on('data', (c) => (out += c));
    child.on('error', () => resolve(''));
    child.on('close', () => resolve(out.trim().split('\n')[0].slice(0, 80)));
    setTimeout(() => child.kill(), 10_000);
  });
}

const clis = {};
async function detect() {
  for (const name of ['claude', 'codex']) {
    const bin = await which(name);
    clis[name] = bin ? { bin, version: await capture(bin, ['--version']) } : null;
  }
}

function workspaceDir(key) {
  return path.join(root, key);
}

async function exists(p) {
  try {
    await stat(p);
    return true;
  } catch {
    return false;
  }
}

/** A fresh workspace for a first turn, with the skill installed as a project skill (never in your own config). */
async function prepare(spec) {
  const dir = workspaceDir(spec.workspace);
  if (spec.resume) {
    if (!(await exists(dir))) return null;
    await utimes(dir, new Date(), new Date());
    return dir;
  }
  await rm(dir, { recursive: true, force: true });
  await mkdir(dir, { recursive: true });
  if (spec.skill) {
    const skillDir = path.join(dir, ...SKILLS_DIR[spec.cli], spec.skill.name);
    for (const [rel, b64] of Object.entries(spec.skill.files ?? {})) {
      const target = path.resolve(skillDir, rel);
      if (!target.startsWith(skillDir + path.sep)) throw new Error('unsafe skill file path');
      await mkdir(path.dirname(target), { recursive: true });
      await writeFile(target, Buffer.from(b64, 'base64'));
    }
  }
  return dir;
}

/** Your workspace paths, written back as /workspace, so GG Skills reads the output as from its own sandbox and
 * never sees your user name or folders. */
async function rewriter(dir) {
  const forms = new Set([dir]);
  try {
    forms.add(await realpath(dir));
  } catch {
    /* keep the plain path */
  }
  for (const f of [...forms]) forms.add(JSON.stringify(f).slice(1, -1));
  const sorted = [...forms].sort((a, b) => b.length - a.length);
  return (line) => {
    for (const f of sorted) line = line.split(f).join('/workspace');
    return line;
  };
}

/** The CLI's own words when a turn fails (a usage limit, a sign-in that expired), so the chat can show them. */
function failureMessage(line) {
  let d;
  try {
    d = JSON.parse(line);
  } catch {
    return null;
  }
  const text =
    (d?.type === 'error' && d.message) ||
    (d?.type === 'turn.failed' && d.error?.message) ||
    (d?.type === 'result' && d.is_error && typeof d.result === 'string' && d.result) ||
    null;
  return typeof text === 'string' && text.trim() ? text.trim().slice(0, 500) : null;
}

function validRun(s) {
  return (
    s &&
    typeof s === 'object' &&
    KEY.test(s.workspace ?? '') &&
    ['claude', 'codex'].includes(s.cli) &&
    MODEL.test(s.model ?? '') &&
    typeof s.prompt === 'string' &&
    s.prompt.length > 0 &&
    s.prompt.length < 100_000 &&
    (s.resume === undefined || s.resume === null || SESSION.test(s.resume)) &&
    (s.skill === undefined ||
      s.skill === null ||
      (SKILL.test(s.skill.name ?? '') && typeof s.skill.files === 'object' && s.skill.files !== null)) &&
    (s.timeout_s === undefined || (Number.isFinite(s.timeout_s) && s.timeout_s > 0))
  );
}

async function run(spec, req, res) {
  res.writeHead(200, { 'content-type': 'application/x-ndjson', 'cache-control': 'no-store' });
  const emit = (obj) => res.write(JSON.stringify(obj) + '\n');
  const cli = clis[spec.cli];
  if (!cli) {
    emit({ type: 'exit', exit_code: null, error: 'cli_missing' });
    return res.end();
  }
  const dir = await prepare(spec);
  if (!dir) {
    emit({ type: 'exit', exit_code: null, error: 'workspace_gone', version: cli.version });
    return res.end();
  }
  const rewrite = await rewriter(dir);
  const shell = process.platform === 'win32' && /\.(cmd|bat)$/i.test(cli.bin);
  const grouped = process.platform !== 'win32';
  const child = spawn(cli.bin, cliArgs(spec), { cwd: dir, shell, detached: grouped, stdio: ['pipe', 'pipe', 'pipe'] });
  running += 1;
  const label = `${spec.workspace} · ${spec.cli} ${spec.model}${spec.resume ? ' (follow-up)' : ''}`;
  console.log(`  ▶ ${label}`);
  let error = null;
  let finished = false;
  const kill = () => {
    try {
      process.kill(grouped ? -child.pid : child.pid, 'SIGKILL');
    } catch {
      /* already gone */
    }
  };
  const timer = setTimeout(
    () => {
      error = 'timeout';
      kill();
    },
    Math.min(spec.timeout_s ?? 3600, 3600) * 1000,
  );
  // The page went away (closed, reloaded, stopped the chat): stop the CLI too.
  res.on('close', () => {
    if (!finished) {
      error = error ?? 'stopped';
      kill();
    }
  });
  let stderr = '';
  let message = null;
  child.stderr.on('data', (c) => (stderr = (stderr + c).slice(-2000)));
  child.stdin.on('error', () => {});
  child.stdin.end(spec.prompt);
  createInterface({ input: child.stdout }).on('line', (line) => {
    if (!line.trim()) return;
    const out = rewrite(line);
    message = failureMessage(out) ?? message;
    emit({ type: 'line', line: out });
  });
  child.on('error', (err) => {
    error = 'failed';
    stderr += String(err);
  });
  child.on('close', (code) => {
    finished = true;
    clearTimeout(timer);
    running -= 1;
    if (code !== 0 && !error) error = 'failed';
    console.log(`  ${error ? '✗' : '✓'} ${label}${error ? ` — ${error}` : ''}`);
    if (error === 'failed' && stderr.trim()) console.log(`    ${rewrite(stderr.trim()).split('\n').slice(-3).join('\n    ')}`);
    emit({ type: 'exit', exit_code: code, error, version: cli.version, ...(error && message ? { message } : {}) });
    res.end();
  });
}

/** The files a side made, breadth first, within the caps; your skill copy and dependency folders are left out. */
async function listFiles(dir) {
  const found = [];
  let level = [''];
  while (level.length) {
    const next = [];
    for (const rel of level) {
      let entries;
      try {
        entries = await readdir(path.join(dir, rel), { withFileTypes: true });
      } catch {
        continue;
      }
      entries.sort((a, b) => a.name.localeCompare(b.name));
      for (const e of entries) {
        const child = rel ? `${rel}/${e.name}` : e.name;
        if (e.isDirectory()) {
          if (!SKIP_DIRS.has(e.name)) next.push(child);
        } else if (e.isFile()) {
          const st = await lstat(path.join(dir, child));
          if (st.isFile() && st.size <= MAX_FILE_BYTES) found.push({ path: child, size: st.size });
        }
      }
    }
    level = next;
  }
  const kept = [];
  let total = 0;
  for (const f of found) {
    if (kept.length >= MAX_FILES || total + f.size > MAX_TOTAL_BYTES) break;
    kept.push(f);
    total += f.size;
  }
  return kept;
}

async function cleanup() {
  let entries = [];
  try {
    entries = await readdir(root, { withFileTypes: true });
  } catch {
    return;
  }
  for (const e of entries) {
    const dir = path.join(root, e.name);
    try {
      if (Date.now() - (await stat(dir)).mtimeMs > WORKSPACE_TTL_MS) await rm(dir, { recursive: true, force: true });
    } catch {
      /* gone already */
    }
  }
}

async function readJson(req) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY) throw Object.assign(new Error('too large'), { status: 413 });
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString());
}

const server = http.createServer(async (req, res) => {
  const origin = req.headers.origin;
  const send = (code, data) => {
    if (res.headersSent) return res.end();
    res.writeHead(code, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    res.end(JSON.stringify(data));
  };
  // Only GG Skills' pages, only by this machine's own address (no DNS rebinding).
  if (![`localhost:${port}`, `127.0.0.1:${port}`].includes(req.headers.host) || (origin && !origins.has(origin)))
    return send(403, { error: 'GG Skills pages only' });
  if (origin) res.setHeader('access-control-allow-origin', origin);
  res.setHeader('vary', 'Origin');
  res.setHeader('access-control-allow-methods', 'GET, POST, OPTIONS');
  res.setHeader('access-control-allow-headers', 'Content-Type');
  // Chrome's Private Network Access: an HTTPS page calling 127.0.0.1 must be let in explicitly.
  if (req.headers['access-control-request-private-network'] === 'true')
    res.setHeader('access-control-allow-private-network', 'true');
  if (req.method === 'OPTIONS') return send(204, null);

  const url = new URL(req.url ?? '/', `http://127.0.0.1:${port}`);
  try {
    if (req.method === 'GET' && url.pathname === '/health') {
      const show = (c) => (c ? { found: true, version: c.version } : { found: false });
      return send(200, { ok: true, name: 'gg-login', version: VERSION, clis: { claude: show(clis.claude), codex: show(clis.codex) } });
    }
    // Reading files is only for a page with an allowed Origin; plain navigation sends none.
    if (!origin) return send(403, { error: 'GG Skills pages only' });
    if (req.method === 'POST' && url.pathname === '/run') {
      if (req.headers['content-type']?.split(';')[0] !== 'application/json') return send(415, { error: 'JSON required' });
      const spec = await readJson(req);
      if (!validRun(spec)) return send(400, { error: 'invalid run' });
      if (running >= MAX_RUNS) return send(429, { error: 'busy' });
      return await run(spec, req, res);
    }
    const key = url.searchParams.get('workspace') ?? '';
    if (req.method === 'GET' && (url.pathname === '/files' || url.pathname === '/file')) {
      if (!KEY.test(key)) return send(400, { error: 'invalid workspace' });
      const dir = workspaceDir(key);
      if (!(await exists(dir))) return send(404, { error: 'no such workspace' });
      if (url.pathname === '/files') return send(200, { files: await listFiles(dir) });
      const rel = url.searchParams.get('path') ?? '';
      const allowed = new Set((await listFiles(dir)).map((f) => f.path));
      if (!allowed.has(rel)) return send(404, { error: 'no such file' });
      const handle = await open(path.join(dir, rel), constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0));
      res.writeHead(200, { 'content-type': 'application/octet-stream', 'cache-control': 'no-store' });
      return handle.createReadStream().pipe(res);
    }
    return send(404, { error: 'unknown route' });
  } catch (err) {
    return send(err.status ?? (err instanceof SyntaxError ? 400 : 500), { error: err.message });
  }
});

await detect();
await mkdir(root, { recursive: true });
await cleanup();
setInterval(cleanup, 10 * 60_000).unref();

server
  .on('error', (err) => {
    console.error(
      err.code === 'EADDRINUSE' ? `Port ${port} is in use. Is gg-login already running? (set GG_LOGIN_PORT to change)` : err.message,
    );
    process.exit(1);
  })
  .listen(port, '127.0.0.1', () => {
    const mark = (c) => (c ? `✓ ${c.version || 'found'}` : '✗ not found');
    console.log(`
  GG Skills · gg-login ${VERSION}
  ─────────────────────────────────────
  Listening   http://127.0.0.1:${port}
  claude      ${mark(clis.claude)}
  codex       ${mark(clis.codex)}

  Open GG Skills and pick "My computer" in the composer. Keep this running while your chats run.
${clis.claude || clis.codex ? '' : '\n  ⚠  Neither CLI is on your PATH. Install and sign in to Claude Code or Codex first.\n'}`);
  });
