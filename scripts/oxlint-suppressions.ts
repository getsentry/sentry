import assert from 'node:assert/strict';
import {execFileSync, spawn, spawnSync} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import {
  appendFileSync,
  cpSync,
  existsSync,
  linkSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  realpathSync,
  renameSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs';
import {createRequire} from 'node:module';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';

import type {OxlintConfig} from 'oxlint';

// Native suppression counts deliberately allow replacements within one file/rule.
type Suppressions = Record<string, Record<string, {count: number}>>;
type Assets = Record<string, string | null>;
type Lease = {
  pid: number;
  token: string;
  assets?: Assets;
  original?: string | null;
  policies?: string[];
  policy?: string;
};
type Finding = {
  column: number;
  file: string;
  line: number;
  message: string;
  rule: string;
};
const root = realpathSync(process.cwd());
const assetName = 'oxlint-suppressions.json';
const asset = path.join(root, assetName);
let projects: string[] = [];
// Workspaces with their own oxlint.config.ts lint separately from the root.
const isolated: string[] = [];
const stateDirectory = path.join(root, '.artifacts/lint-incubator/transactions');
const lock = path.join(stateDirectory, 'owner.json');
const require = createRequire(path.join(root, 'package.json'));
const nativeCLI = path.join(path.dirname(require.resolve('oxlint')), 'cli.js');
const formatterCLI = path.join(path.dirname(require.resolve('oxfmt')), 'cli.js');
const typeAwareBackend = fileURLToPath(
  new URL('bin/tsrs-lint', import.meta.resolve('tsrs/package.json'))
);

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function canonicalRule(rule: string) {
  return rule.replace(/^eslint\//, '');
}

function validPath(file: string) {
  return (
    file.length > 0 &&
    !file.includes('\\') &&
    !file.includes('\0') &&
    !path.isAbsolute(file) &&
    file.split('/').every(part => part !== '' && part !== '.' && part !== '..')
  );
}

function parseSuppressions(bytes: string, allowed?: Set<string>): Suppressions {
  const value: unknown = JSON.parse(bytes);
  assert(record(value), 'Suppressions must be a path -> rule -> {count} object');
  for (const [file, rules] of Object.entries(value)) {
    assert(validPath(file) && record(rules), `Invalid suppression path ${file}`);
    assert(Object.keys(rules).length > 0, `Empty suppression entry ${file}`);
    for (const [rule, budget] of Object.entries(rules)) {
      assert(
        rule.length > 0 &&
          canonicalRule(rule) === rule &&
          (!allowed || allowed.has(rule)),
        `Suppression rule ${rule} is not enrolled. Use the canonical native rule key.`
      );
      assert(
        record(budget) &&
          Object.keys(budget).length === 1 &&
          Number.isSafeInteger(budget.count) &&
          Number(budget.count) > 0,
        `Invalid suppression count for ${file} ${rule}`
      );
    }
  }
  return value as Suppressions;
}

function serialize(value: Suppressions) {
  return `${JSON.stringify(
    Object.fromEntries(
      Object.entries(value)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([file, rules]) => [
          file,
          Object.fromEntries(
            Object.entries(rules).sort(([a], [b]) => a.localeCompare(b))
          ),
        ])
    ),
    null,
    2
  )}\n`;
}

// Budgets are committed, so we write them the way the format hook would, using the
// same oxfmt config and ignore patterns.
function formatAsset(name: string, bytes: string) {
  return execFileSync(process.execPath, [formatterCLI, '--stdin-filepath', name], {
    cwd: root,
    encoding: 'utf8',
    input: bytes,
    maxBuffer: 64 * 1024 * 1024,
  });
}

function atomicWrite(file: string, bytes: string | Uint8Array) {
  const temporary = `${file}.${randomUUID()}.tmp`;
  try {
    writeFileSync(temporary, bytes, {flag: 'wx'});
    renameSync(temporary, file);
  } finally {
    rmSync(temporary, {force: true});
  }
}

function alive(pid: number) {
  assert(Number.isSafeInteger(pid) && pid > 0, 'Invalid transaction owner');
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return (error as NodeJS.ErrnoException).code !== 'ESRCH';
  }
}

function assetFor(project: string) {
  return project ? project + '/' + assetName : assetName;
}

function assetPath(file: string) {
  assert(
    validPath(file) && path.basename(file) === assetName,
    'Invalid suppression asset path'
  );
  const target = path.join(root, file);
  assert(
    realpathSync(path.dirname(target)) === path.dirname(target),
    'Suppression asset directory must not be a symlink'
  );
  assert(
    !existsSync(target) || realpathSync(target) === target,
    'Suppression asset must not be a symlink'
  );
  return target;
}

function readLease(file: string): Lease {
  const lease = JSON.parse(readFileSync(file, 'utf8')) as Lease;
  assert(typeof lease.token === 'string' && /^[\da-f-]+$/.test(lease.token));
  assert(
    lease.original === undefined ||
      lease.original === null ||
      typeof lease.original === 'string'
  );
  assert(
    lease.policy === undefined ||
      /^\.oxlint-incubator-[\da-f-]+\.json$/.test(lease.policy)
  );
  assert(
    typeof lease.original !== 'string' ||
      Buffer.from(lease.original, 'base64').toString('base64') === lease.original,
    `Corrupt lint transaction backup ${file}. Repair it before retrying.`
  );
  if (lease.policies !== undefined) {
    assert(Array.isArray(lease.policies));
    for (const policy of lease.policies) {
      assert(
        validPath(policy) &&
          /^\.oxlint-incubator-[\da-f-]+\.json$/.test(path.basename(policy)),
        'Invalid transaction policy'
      );
    }
  }
  if (lease.assets !== undefined) {
    assert(record(lease.assets), 'Invalid lint transaction assets');
    for (const [name, bytes] of Object.entries(lease.assets)) {
      assetPath(name);
      assert(
        bytes === null ||
          (typeof bytes === 'string' &&
            Buffer.from(bytes, 'base64').toString('base64') === bytes),
        'Corrupt lint transaction asset'
      );
    }
  }
  alive(lease.pid);
  return lease;
}

function claim(file: string, lease: Lease) {
  const candidate = path.join(stateDirectory, `${lease.token}.tmp`);
  writeFileSync(candidate, JSON.stringify(lease), {flag: 'wx'});
  try {
    linkSync(candidate, file);
    return true;
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'EEXIST') {
      throw error;
    }
    return false;
  } finally {
    rmSync(candidate, {force: true});
  }
}

// Leave matching files untouched so watchers and editors only see real budget changes.
function restoreAssets(assets: Assets) {
  for (const [name, original] of Object.entries(assets)) {
    const target = assetPath(name);
    const current = existsSync(target) ? readFileSync(target) : null;
    if (original === null) {
      if (current !== null) {
        rmSync(target, {force: true});
      }
    } else {
      const bytes = Buffer.from(original, 'base64');
      if (current === null || !current.equals(bytes)) {
        atomicWrite(target, bytes);
      }
    }
  }
}

// Native oxlint only reads the suppression file in its working directory, so only the
// root and isolated project assets can hide findings from a scan.
function scannedAssets() {
  return [assetName, ...isolated.map(assetFor)];
}

function flatten(assets: Assets, allowed?: Set<string>) {
  const result: Suppressions = Object.create(null);
  for (const [name, bytes] of Object.entries(assets)) {
    if (bytes === null) {
      continue;
    }
    const prefix = path.dirname(name);
    for (const [file, rules] of Object.entries(
      parseSuppressions(Buffer.from(bytes, 'base64').toString('utf8'), allowed)
    )) {
      const key = prefix === '.' ? file : prefix + '/' + file;
      assert(!Object.hasOwn(result, key), 'Overlapping suppression ownership for ' + key);
      result[key] = rules;
    }
  }
  return result;
}

function partition(counts: Suppressions): Assets {
  const result = Object.fromEntries(
    projects.map(project => [assetFor(project), Object.create(null) as Suppressions])
  );
  for (const [file, rules] of Object.entries(counts)) {
    const project = projects.find(
      prefix => prefix === '' || file.startsWith(prefix + '/')
    )!;
    result[assetFor(project)]![project ? file.slice(project.length + 1) : file] = rules;
  }
  const rootFiles = Object.keys(result[assetName]!);
  assert(
    rootFiles.length === 0 ||
      spawnSync('git', ['-C', root, 'check-ignore', '-q', assetName]).status !== 0,
    `${assetName} is gitignored, so files outside pnpm workspaces cannot have suppression budgets. Fix or disable these violations: ${rootFiles.join(', ')}`
  );
  return Object.fromEntries(
    Object.entries(result).map(([name, budgets]) => [
      name,
      Object.keys(budgets).length > 0
        ? Buffer.from(formatAsset(name, serialize(budgets))).toString('base64')
        : null,
    ])
  );
}

function rollback(lease: Lease) {
  if (lease.assets) {
    restoreAssets(lease.assets);
  } else if (lease.original !== undefined) {
    // Leases written before workspace assets only journaled the root asset.
    restoreAssets({[assetName]: lease.original});
  }
  for (const policy of [lease.policy, ...(lease.policies ?? [])]) {
    if (policy) {
      rmSync(path.join(root, policy), {force: true});
    }
  }
  rmSync(lock, {force: true});
}

async function acquire() {
  mkdirSync(stateDirectory, {recursive: true});
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    const lease: Lease = {pid: process.pid, token: randomUUID()};
    if (claim(lock, lease)) {
      return lease;
    }
    try {
      const abandoned = readLease(lock);
      if (!alive(abandoned.pid)) {
        let previous = abandoned;
        while (!alive(previous.pid)) {
          const recovery = path.join(stateDirectory, `${previous.token}.recovery.json`);
          if (claim(recovery, lease)) {
            const latest = readLease(lock);
            if (latest.token !== abandoned.token) {
              break;
            }
            rollback(latest);
            break;
          }
          previous = readLease(recovery);
        }
      }
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') {
        throw error;
      }
    }
    await delay(25);
  }
  throw new Error('Another lint transaction is still running. Retry after it finishes.');
}

async function transaction<T>(
  operation: (
    originals: Assets,
    updateLease: (patch: Pick<Lease, 'assets' | 'policy' | 'policies'>) => void
  ) => Promise<T>
) {
  const lease = await acquire();
  const updateLease = (patch: Pick<Lease, 'assets' | 'policy' | 'policies'>) => {
    const next = {...lease, ...patch};
    atomicWrite(lock, JSON.stringify(next));
    Object.assign(lease, next);
  };
  try {
    const originals = Object.fromEntries(
      projects.map(project => {
        const name = assetFor(project);
        const target = assetPath(name);
        return [
          name,
          existsSync(target) ? readFileSync(target).toString('base64') : null,
        ];
      })
    );
    updateLease({assets: originals});
    return await operation(originals, updateLease);
  } finally {
    rollback(lease);
  }
}

function git(directory: string, args: string[]) {
  return execFileSync('git', ['-C', directory, ...args], {
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
    stdio: ['ignore', 'pipe', 'pipe'],
  }).trim();
}

function revision(ref: string) {
  assert(ref.length > 0, 'The base revision cannot be empty');
  return git(root, ['rev-parse', '--verify', '--end-of-options', `${ref}^{commit}`]);
}

async function nativeScan(directory: string, allowed: Set<string>, policy: string) {
  const result = await new Promise<{
    status: number | null;
    stderr: string;
    stdout: string;
  }>((resolve, reject) => {
    const child = spawn(
      process.execPath,
      [
        nativeCLI,
        '-c',
        policy,
        '--disable-nested-config',
        '--format',
        'json',
        '--no-error-on-unmatched-pattern',
        '.',
      ],
      {
        cwd: directory,
        env: {
          ...process.env,
          OXLINT_TSGOLINT_PATH: typeAwareBackend,
          SENTRY_OXLINT_TYPEAWARE: 'true',
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      }
    );
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', chunk => {
      stdout += chunk;
    });
    child.stderr.on('data', chunk => {
      stderr += chunk;
    });
    child.on('error', reject);
    child.on('close', status => resolve({status, stdout, stderr}));
  });
  if (result.stderr) {
    process.stderr.write(result.stderr);
  }
  assert(result.status === 0 || result.status === 1, `Oxlint failed: ${result.stderr}`);
  const output: {
    diagnostics: Array<{
      filename: string;
      labels: Array<{span: {column: number; line: number}}>;
      message: string;
      severity: string;
      code?: string | null;
    }>;
  } = JSON.parse(result.stdout);
  const counts: Suppressions = Object.create(null);
  const findings: Finding[] = [];
  for (const diagnostic of output.diagnostics) {
    const match = /^(.+)\(([^()]+)\)$/.exec(diagnostic.code ?? '');
    assert(
      match && diagnostic.severity === 'error',
      `Unclassified oxlint diagnostic: ${JSON.stringify(diagnostic)}`
    );
    const rule = canonicalRule(`${match[1]}/${match[2]}`);
    assert(allowed.has(rule), `Unexpected oxlint rule ${rule}`);
    const filename = diagnostic.filename.startsWith('file:')
      ? fileURLToPath(diagnostic.filename)
      : diagnostic.filename;
    const file = path.isAbsolute(filename)
      ? path.relative(directory, filename)
      : filename;
    assert(validPath(file), `Invalid diagnostic path ${file}`);
    const {span} = diagnostic.labels[0]!;
    const rules = (counts[file] ??= Object.create(null));
    (rules[rule] ??= {count: 0}).count++;
    findings.push({
      file,
      rule,
      line: span.line,
      column: span.column,
      message: diagnostic.message,
    });
  }
  assert(
    result.status === 0 || findings.length > 0,
    'Oxlint failed without classified diagnostics'
  );
  return {counts, findings};
}

async function rawScan(directory: string, allowed: Set<string>, policy: string) {
  const scanned = await nativeScan(directory, allowed, policy);
  const counts: Suppressions = Object.create(null);
  const findings = scanned.findings.filter(
    finding => !isolated.some(project => finding.file.startsWith(project + '/'))
  );
  for (const [file, rules] of Object.entries(scanned.counts)) {
    if (!isolated.some(project => file.startsWith(project + '/'))) {
      counts[file] = rules;
    }
  }
  const template: OxlintConfig = JSON.parse(readFileSync(policy, 'utf8'));
  for (const project of isolated) {
    const projectRoot = path.join(directory, project);
    if (!existsSync(projectRoot)) {
      continue;
    }
    const {default: config}: {default: OxlintConfig} = await import(
      pathToFileURL(path.join(root, project, 'oxlint.config.ts')).href
    );
    const projectRequire = createRequire(path.join(root, project, 'package.json'));
    const enrolledRules = (rules: OxlintConfig['rules']) =>
      Object.fromEntries(
        Object.entries(rules ?? {})
          .filter(([rule]) => allowed.has(canonicalRule(rule)))
          .map(([rule, value]) => {
            const severity = Array.isArray(value) ? value[0] : value;
            return [
              rule,
              severity === 'off' || severity === 0
                ? value
                : Array.isArray(value)
                  ? ['error', ...value.slice(1)]
                  : 'error',
            ];
          })
      );
    const projectPolicy = path.join(projectRoot, path.basename(policy));
    atomicWrite(
      projectPolicy,
      JSON.stringify({
        ...config,
        options: template.options,
        categories: template.categories,
        rules: enrolledRules(config.rules),
        overrides: config.overrides?.map(({rules, ...context}) => ({
          ...context,
          rules: enrolledRules(rules),
        })),
        jsPlugins: config.jsPlugins?.map(plugin =>
          typeof plugin === 'string'
            ? projectRequire.resolve(plugin)
            : {...plugin, specifier: projectRequire.resolve(plugin.specifier)}
        ),
      })
    );
    try {
      const current = await nativeScan(projectRoot, allowed, projectPolicy);
      for (const [file, rules] of Object.entries(current.counts)) {
        const full = project + '/' + file;
        if (
          !isolated.some(
            child => child.startsWith(project + '/') && full.startsWith(child + '/')
          )
        ) {
          counts[full] = rules;
        }
      }
      findings.push(
        ...current.findings
          .filter(
            finding =>
              !isolated.some(
                child =>
                  child.startsWith(project + '/') &&
                  (project + '/' + finding.file).startsWith(child + '/')
              )
          )
          .map(finding => ({...finding, file: project + '/' + finding.file}))
      );
    } finally {
      rmSync(projectPolicy, {force: true});
    }
  }
  return {counts, findings};
}

function fits(current: Suppressions, baseline: Suppressions, findings: Finding[] = []) {
  const increases: string[] = [];
  for (const [file, rules] of Object.entries(current)) {
    for (const [rule, {count}] of Object.entries(rules)) {
      const budget = baseline[file]?.[rule]?.count ?? 0;
      if (count > budget) {
        increases.push(`${file} ${rule}: ${count} violations, budget ${budget}`);
      }
    }
  }
  if (increases.length > 0) {
    if (findings.length > 0) {
      increases.push('Current violations for over-budget file/rule pairs:');
      for (const {file, line, column, rule, message} of findings) {
        if (current[file]![rule]!.count > (baseline[file]?.[rule]?.count ?? 0)) {
          increases.push(`${file}:${line}:${column} ${rule} ${message}`);
        }
      }
    }
    process.exitCode = 1;
    throw new Error(`New incubator violations:\n${increases.join('\n')}`);
  }
}

function transferRenames(base: string, counts: Suppressions) {
  const changes = git(root, [
    'diff',
    '--name-status',
    '-z',
    '--find-renames=100%',
    base,
    '--',
  ]).split('\0');
  for (let index = 0; index < changes.length;) {
    const status = changes[index++]!;
    const oldFile = changes[index++]!;
    if (status.startsWith('R') || status.startsWith('C')) {
      const newFile = changes[index++]!;
      if (
        status === 'R100' &&
        !existsSync(path.join(root, oldFile)) &&
        counts[oldFile] &&
        !counts[newFile]
      ) {
        counts[newFile] = counts[oldFile];
        delete counts[oldFile];
      }
    }
  }
  return counts;
}

function changedFiles(base: string) {
  return [
    ...git(root, ['diff', '--name-only', '--no-renames', '-z', base, '--']).split('\0'),
    ...git(root, ['ls-files', '--others', '--exclude-standard', '-z']).split('\0'),
  ].filter(Boolean);
}

function committedBudgets(base: string, allowed?: Set<string>) {
  const names = git(root, ['ls-tree', '-r', '--name-only', '-z', base])
    .split('\0')
    .filter(file => path.basename(file) === assetName);
  return flatten(
    Object.fromEntries(
      names.map(name => [
        name,
        Buffer.from(git(root, ['show', base + ':' + name])).toString('base64'),
      ])
    ),
    allowed
  );
}

// Merges that are not up to date with master can each prune budgets independently,
// so master can carry budgets above live debt. That inherited slack is not new debt.
// A change must prune only budgets it edited and reductions in live debt since the
// base, including reductions caused indirectly by edits to other files.
function staleBudgets(
  committed: Suppressions,
  counts: Suppressions,
  base?: {counts: Suppressions; ref: string}
) {
  const stale: Array<{count: number; file: string; rule: string}> = [];
  for (const [file, rules] of Object.entries(committed)) {
    for (const [rule, {count}] of Object.entries(rules)) {
      if (count > (counts[file]?.[rule]?.count ?? 0)) {
        stale.push({file, rule, count});
      }
    }
  }
  const live = (file: string, rule: string) => counts[file]?.[rule]?.count ?? 0;
  const baseBudgets = base && stale.length > 0 ? committedBudgets(base.ref) : undefined;
  if (base && baseBudgets) {
    transferRenames(base.ref, baseBudgets);
  }
  const owned = stale.filter(
    ({file, rule, count}) =>
      base !== undefined &&
      (baseBudgets?.[file]?.[rule]?.count !== count ||
        live(file, rule) < (base.counts[file]?.[rule]?.count ?? 0))
  );
  const describe = ({file, rule, count}: (typeof stale)[number]) =>
    `${file} ${rule}: budget ${count}, ${live(file, rule)} violations`;
  return {
    owned: owned.map(describe),
    inherited: stale.filter(entry => !owned.includes(entry)).map(describe),
  };
}

function warn(title: string, details: string[]) {
  console.warn([title, ...details].join('\n'));
  if (process.env.GITHUB_ACTIONS === 'true') {
    const escape = (value: string) =>
      value.replaceAll('%', '%25').replaceAll('\r', '%0D').replaceAll('\n', '%0A');
    console.log(`::warning title=${escape(title)}::${escape(details.join('\n'))}`);
  }
}

async function ciBaseline(base: string, allowed: Set<string>, policy: string) {
  const policyChanged = changedFiles(base).some(
    file =>
      [
        'oxlint.config.ts',
        'oxlint.base.ts',
        'scripts/oxlint-suppressions.ts',
        'pnpm-lock.yaml',
        'pnpm-workspace.yaml',
        '.node-version',
      ].includes(file) ||
      file.startsWith('static/oxlint/') ||
      /(^|\/)oxlint\.(?:config|base)\.[cm]?[jt]s$/.test(file) ||
      /(^|\/)(?:package\.json|tsconfig[^/]*\.json|\.(?:git|eslint|oxlint)ignore)$/.test(
        file
      )
  );
  const budgets =
    process.env.SENTRY_OXLINT_VERIFIED_BASE === base && !policyChanged
      ? committedBudgets(base, allowed)
      : undefined;
  return budgets ? transferRenames(base, budgets) : baseScan(base, allowed, policy);
}

async function baseScan(base: string, allowed: Set<string>, policy: string) {
  const directory = realpathSync(
    mkdtempSync(path.join(tmpdir(), 'lint-incubator-base-'))
  );
  try {
    const archive = path.join(directory, 'source.tar');
    git(root, ['archive', '--format=tar', '-o', archive, base]);
    execFileSync('tar', ['-xf', archive, '-C', directory]);
    rmSync(archive);
    const workspaces: unknown = JSON.parse(
      execFileSync('pnpm', ['list', '--recursive', '--depth', '-1', '--json'], {
        cwd: root,
        encoding: 'utf8',
      })
    );
    assert(Array.isArray(workspaces), 'Invalid pnpm workspace list');
    const workspaceTargets = new Map<string, string>();
    for (const workspace of workspaces) {
      assert(record(workspace) && typeof workspace.path === 'string');
      const relative = path.relative(root, workspace.path);
      assert(relative === '' || validPath(relative), 'Invalid workspace path');
      workspaceTargets.set(realpathSync(workspace.path), path.join(directory, relative));
    }
    for (const [workspace, baseWorkspace] of workspaceTargets) {
      const source = path.join(workspace, 'node_modules');
      const target = path.join(baseWorkspace, 'node_modules');
      if (!existsSync(source) || !existsSync(baseWorkspace)) {
        continue;
      }
      rmSync(target, {recursive: true, force: true});
      mkdirSync(target);
      const dependencies = readdirSync(source).flatMap(name =>
        name.startsWith('@')
          ? readdirSync(path.join(source, name)).map(dependency =>
              path.join(name, dependency)
            )
          : [name]
      );
      for (const dependency of dependencies) {
        const installed = realpathSync(path.join(source, dependency));
        const destination = path.join(target, dependency);
        mkdirSync(path.dirname(destination), {recursive: true});
        symlinkSync(workspaceTargets.get(installed) ?? installed, destination);
      }
    }
    const tracked = (ref?: string) =>
      git(
        root,
        ref
          ? ['ls-tree', '-r', '--name-only', '-z', ref]
          : ['ls-files', '--cached', '--others', '--exclude-standard', '-z']
      )
        .split('\0')
        .filter(Boolean);
    const isIgnore = (file: string) => /(^|\/)\.(?:git|eslint|oxlint)ignore$/.test(file);
    for (const file of tracked(base).filter(isIgnore)) {
      rmSync(path.join(directory, file), {force: true});
    }
    for (const file of tracked().filter(isIgnore)) {
      if (existsSync(path.join(root, file))) {
        mkdirSync(path.dirname(path.join(directory, file)), {recursive: true});
        cpSync(path.join(root, file), path.join(directory, file), {
          recursive: true,
          dereference: true,
        });
      }
    }
    for (const file of tracked(base).filter(name => path.basename(name) === assetName)) {
      rmSync(path.join(directory, file), {force: true});
    }
    const basePolicy = path.join(directory, '.oxlint-incubator-policy.json');
    cpSync(policy, basePolicy);
    const {counts} = await rawScan(directory, allowed, basePolicy);
    return transferRenames(base, counts);
  } finally {
    rmSync(directory, {recursive: true, force: true});
  }
}

async function main() {
  const args = process.argv.slice(2);
  const maintenance = ['check', 'ci', 'enroll', 'prune', 'backlog', 'snapshot'] as const;
  const command = maintenance.find(action => args[0] === `--${action}`);
  const {values, positionals} = parseArgs({
    args: command ? args.slice(1) : [],
    options: {
      base: {type: 'string'},
      rule: {type: 'string'},
      file: {type: 'string'},
      json: {type: 'boolean'},
      help: {type: 'boolean', short: 'h'},
    },
    allowPositionals: true,
  });
  if (args[0] === '--help' || args[0] === '-h' || values.help) {
    console.log(`Usage: pnpm run lint:js [native options] [paths...]
       pnpm run lint:suppressions --<maintenance> [options]

Ordinary lint forwards native options below and uses the committed policy.
Configuration, rule, and suppression overrides are rejected.
Successful --fix runs reduce suppression budgets for checked files.
Put a maintenance flag first. Maintenance always scans all files.

  --check [--base REF]     Compare debt with trusted source at REF.
                          Defaults to the merge base of HEAD and origin/master.
  --ci [--base REF]        Verify committed budgets match live debt and fit REF.
                          Reuse verified REF budgets unless lint policy changed.
                          Stale budgets fail only for edited budgets or debt
                          reduced since REF, and only warn without --base.
  --enroll --base REF      Enroll rules using trusted source at REF.
  --prune                 Reduce remaining budgets with a full type-aware scan.
  --backlog [--rule RULE] [--file PATH] [--json]
                          Show unsuppressed findings with optional filters.
  --snapshot              Print live counts in the native suppression format.
  -h, --help              Show wrapper and native oxlint help.

Native oxlint options:
`);
    process.argv = [process.execPath, nativeCLI, '--help'];
    await import(pathToFileURL(nativeCLI).href);
    return;
  }
  if (command) {
    assert(positionals.length === 0, 'Unexpected positional arguments');
    assert(
      values.base === undefined || ['check', 'ci', 'enroll'].includes(command),
      '--base is only supported by --check, --ci, and --enroll'
    );
    assert(
      values.base === undefined || values.base.length > 0,
      'The base revision cannot be empty'
    );
    assert(
      command !== 'enroll' || values.base !== undefined,
      'Enrollment requires an explicit --base REF'
    );
    assert(
      (values.rule === undefined && values.file === undefined) || command === 'backlog',
      'Filters are only supported by --backlog'
    );
    if (values.file) {
      assert(validPath(values.file), 'Use a repository-relative file path');
    }
    process.env.SENTRY_OXLINT_TYPEAWARE = 'true';
  } else {
    const forbidden =
      /^(?:--(?:suppress-all|prune-suppressions|config|init|lsp|allow|warn|deny|disable-.*|ignore-path|ignore-pattern|tsconfig)(?:=|$)|-[cAWD])/;
    assert(
      !args.some(arg => forbidden.test(arg)),
      'Use the committed lint policy. Use --enroll or --prune for suppression changes.'
    );
  }
  const workspaces: unknown = JSON.parse(
    execFileSync('pnpm', ['list', '--recursive', '--depth', '-1', '--json'], {
      cwd: root,
      encoding: 'utf8',
    })
  );
  assert(Array.isArray(workspaces), 'Invalid pnpm workspace list');
  projects = [
    ...new Set([
      '',
      ...workspaces.map(workspace => {
        assert(record(workspace) && typeof workspace.path === 'string');
        const relative = path.relative(root, workspace.path);
        assert(relative === '' || validPath(relative), 'Invalid workspace path');
        return relative;
      }),
    ]),
  ].sort((a, b) => b.length - a.length);
  isolated.push(
    ...projects.filter(
      project => project && existsSync(path.join(root, project, 'oxlint.config.ts'))
    )
  );
  const knownAssets = new Set(projects.map(assetFor));
  for (const file of existsSync(path.join(root, '.git'))
    ? git(root, ['ls-files', '--cached', '--others', '--exclude-standard', '-z']).split(
        '\0'
      )
    : []) {
    assert(
      path.basename(file) !== assetName || knownAssets.has(file),
      'Suppression asset is outside a pnpm workspace: ' + file
    );
  }
  process.env.SENTRY_OXLINT_ENFORCE = 'true';
  const {default: config, incubator}: {default: OxlintConfig; incubator: OxlintConfig} =
    await import(pathToFileURL(path.join(root, 'oxlint.config.ts')).href);
  assert(
    incubator && record(incubator.rules),
    'Export the incubator rules registry from oxlint.config.ts'
  );
  const allowed = new Set<string>();
  for (const [rule, options] of Object.entries(incubator.rules)) {
    const severity = Array.isArray(options) ? options[0] : options;
    assert(
      severity === 'error' || severity === 2,
      `Incubator rule ${rule} must be an error`
    );
    assert(
      JSON.stringify(config.rules?.[rule]) === JSON.stringify(options),
      `Enable ${rule} in the main lint configuration`
    );
    allowed.add(rule);
  }
  for (const override of incubator.overrides ?? []) {
    for (const [rule, options] of Object.entries(override.rules ?? {})) {
      const severity = Array.isArray(options) ? options[0] : options;
      if (severity === 'off' || severity === 0) {
        continue;
      }
      assert(
        severity === 'error' || severity === 2,
        `Incubator rule ${rule} must be an error`
      );
      allowed.add(rule);
    }
  }
  if (!command) {
    await transaction(async (originals, updateLease) => {
      const committed = flatten(originals, allowed);
      // Ordinary lint runs from the root, so it never reads project assets.
      atomicWrite(asset, serialize(committed));
      // The pinned CLI uses this process, so a killed transaction has no orphan writer.
      process.argv = [
        process.execPath,
        nativeCLI,
        '--disable-nested-config',
        '--prune-suppressions',
        ...args,
      ];
      await import(pathToFileURL(nativeCLI).href);
      const options = args.slice(0, args.includes('--') ? args.indexOf('--') : undefined);
      if ((process.exitCode ?? 0) !== 0 || !options.includes('--fix')) {
        return;
      }
      const candidate = parseSuppressions(readFileSync(asset, 'utf8'), allowed);
      fits(candidate, committed);
      // Root lint does not own project policies; maintenance prunes their budgets.
      for (const [file, rules] of Object.entries(committed)) {
        if (isolated.some(project => file.startsWith(project + '/'))) {
          candidate[file] = rules;
        }
      }
      // Oxlint 1.85 puts every type-aware rule in this namespace, so fast fixes retain it.
      if (config.options?.typeAware !== true) {
        for (const [file, rules] of Object.entries(committed)) {
          for (const [rule, budget] of Object.entries(rules)) {
            if (rule.startsWith('typescript/')) {
              (candidate[file] ??= Object.create(null))[rule] = budget;
            }
          }
        }
      }
      const bytes = serialize(candidate);
      if (bytes !== serialize(committed)) {
        updateLease({assets: partition(candidate)});
      }
    });
    return;
  }
  if (values.rule) {
    assert(
      allowed.has(canonicalRule(values.rule)),
      `Rule ${values.rule} is not enrolled`
    );
  }
  let replacement: Suppressions | undefined;
  await transaction(async (originals, updateLease) => {
    const committed = flatten(
      originals,
      ['prune', 'enroll'].includes(command) ? undefined : allowed
    );
    for (const name of scannedAssets()) {
      rmSync(assetPath(name), {force: true});
    }
    const policy = path.join(root, `.oxlint-incubator-${randomUUID()}.json`);
    updateLease({
      policy: path.basename(policy),
      policies: isolated.map(project => project + '/' + path.basename(policy)),
    });
    const absolutePlugin = (specifier: string) => require.resolve(specifier);
    atomicWrite(
      policy,
      JSON.stringify({
        ...config,
        // The same policy runs in the checkout and in a temporary copy of the base.
        // Each scan starts at its own repository root.
        settings: {...config.settings, 'boundaries/root-path': '.'},
        options: {typeAware: true, reportUnusedDisableDirectives: 'off'},
        categories: {
          correctness: 'off',
          suspicious: 'off',
          pedantic: 'off',
          perf: 'off',
          style: 'off',
          restriction: 'off',
          nursery: 'off',
        },
        rules: incubator.rules,
        overrides: config.overrides?.map(({rules, ...context}) => ({
          ...context,
          rules: Object.fromEntries(
            Object.entries(rules ?? {}).filter(([rule]) => allowed.has(rule))
          ),
        })),
        jsPlugins: config.jsPlugins?.map(plugin =>
          typeof plugin === 'string'
            ? absolutePlugin(plugin)
            : {...plugin, specifier: absolutePlugin(plugin.specifier)}
        ),
      })
    );
    try {
      const current = await rawScan(root, allowed, policy);
      if (command === 'backlog') {
        const findings = current.findings.filter(
          item =>
            (!values.rule || item.rule === canonicalRule(values.rule)) &&
            (!values.file || item.file === values.file)
        );
        console.log(
          values.json
            ? JSON.stringify({findings}, null, 2)
            : findings
                .map(
                  item =>
                    `${item.file}:${item.line}:${item.column} ${item.rule} ${item.message}`
                )
                .join('\n')
        );
      } else if (command === 'snapshot') {
        console.log(serialize(current.counts).trimEnd());
      } else if (command === 'prune') {
        const reduced: Suppressions = Object.create(null);
        for (const [file, rules] of Object.entries(current.counts)) {
          for (const [rule, {count}] of Object.entries(rules)) {
            const budget = Math.min(count, committed[file]?.[rule]?.count ?? 0);
            if (budget > 0) {
              (reduced[file] ??= Object.create(null))[rule] = {count: budget};
            }
          }
        }
        fits(current.counts, reduced, current.findings);
        replacement = reduced;
      } else {
        let base: {counts: Suppressions; ref: string} | undefined;
        if (command !== 'ci' || values.base) {
          let ref = values.base;
          if (!ref) {
            ref = git(root, ['merge-base', 'HEAD', revision('origin/master')]);
          }
          ref = revision(ref);
          base = {
            ref,
            counts: await (command === 'ci'
              ? ciBaseline(ref, allowed, policy)
              : baseScan(ref, allowed, policy)),
          };
          fits(current.counts, base.counts, current.findings);
        }
        if (command === 'enroll') {
          replacement = current.counts;
        } else if (command === 'ci') {
          fits(current.counts, committed, current.findings);
          const {owned, inherited} = staleBudgets(committed, current.counts, base);
          if (owned.length > 0) {
            process.exitCode = 1;
            throw new Error(
              [
                'Suppression budgets are stale. Run pnpm run lint:suppressions --prune and commit the updated oxlint-suppressions.json.',
                ...owned,
              ].join('\n')
            );
          }
          if (inherited.length > 0) {
            warn(
              'Ignoring stale suppression budgets inherited from the base. Prune them separately with pnpm run lint:suppressions --prune.',
              inherited
            );
          }
          // Only exact budgets equal live debt, so only they may be reused as a verified
          // baseline by find-verified-lint-base.js.
          if (process.env.GITHUB_OUTPUT) {
            appendFileSync(
              process.env.GITHUB_OUTPUT,
              `budgets=${inherited.length > 0 ? 'stale' : 'exact'}\n`
            );
          }
        }
        console.log('Incubator ratchet passed.');
      }
      if (replacement) {
        // Updating the durable original makes a completed maintenance write recoverable too.
        updateLease({assets: partition(replacement)});
      }
    } finally {
      rmSync(policy, {force: true});
    }
  });
}

try {
  await main();
} catch (error) {
  console.error(error instanceof Error ? error.message : String(error));
  process.exitCode ??= 2;
}
