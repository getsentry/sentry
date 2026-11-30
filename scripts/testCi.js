import {spawn, spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {resolve} from 'node:path';

import {limitHeap, limitWorkers} from './jestLimits.js';

// pnpm runs scripts from each workspace directory. Resolve the processor before
// changing directories so every workspace can use the same CLI argument.
let args = process.argv.slice(2);
for (const [index, arg] of args.entries()) {
  const next = args[index + 1];
  if (arg === '--testResultsProcessor' && next) {
    args[index + 1] = resolve(next);
  } else if (arg.startsWith('--testResultsProcessor=')) {
    args[index] =
      '--testResultsProcessor=' + resolve(arg.slice('--testResultsProcessor='.length));
  }
}

if (
  args.some(arg =>
    /^--(?:findRelatedTests|find-related-tests|runTestsByPath|run-tests-by-path)(?:=|$)/.test(
      arg
    )
  )
) {
  const require = createRequire(new URL('../tests/js/package.json', import.meta.url));
  const {buildArgv, yargsOptions} = createRequire(require.resolve('jest/package.json'))(
    'jest-cli'
  );
  const parsed = await buildArgv(args);
  if (parsed.findRelatedTests || parsed.runTestsByPath) {
    if (parsed.testResultsProcessor) {
      parsed.testResultsProcessor = resolve(parsed.testResultsProcessor);
    }
    // Jest owns option parsing; only positional arguments are file paths.
    args = Object.entries(parsed).flatMap(([name, value]) =>
      Object.hasOwn(yargsOptions, name)
        ? (Array.isArray(value) ? value : [value]).map(item => `--${name}=${item}`)
        : []
    );
    args.push('--', ...Array.from(parsed._, file => resolve(String(file))));
  }
}

let running = /** @type {import('node:child_process').ChildProcess | null} */ (null);

/** @param {number} rootPid */
function listProcessTree(rootPid) {
  const {stdout} = spawnSync('ps', ['-axo', 'pid=,ppid='], {encoding: 'utf8'});
  const processes = stdout
    .trim()
    .split('\n')
    .map(line => line.trim().split(/\s+/).map(Number));
  const tree = new Set([rootPid]);
  for (let size = 0; size !== tree.size;) {
    size = tree.size;
    for (const [pid, parent] of processes) {
      if (pid && parent && tree.has(parent)) {
        tree.add(pid);
      }
    }
  }
  return tree;
}

/**
 * @param {Iterable<number>} pids
 * @param {NodeJS.Signals} signal
 */
function signalAll(pids, signal) {
  for (const pid of pids) {
    try {
      process.kill(pid, signal);
    } catch {
      // It already exited.
    }
  }
}

/**
 * pnpm runs each script in its own process group and starts the next workspace when
 * one is killed, so pause the whole tree before killing any of it.
 *
 * @param {number} rootPid
 */
function killProcessTree(rootPid) {
  let tree = new Set([rootPid]);
  for (let size = 0; size !== tree.size;) {
    size = tree.size;
    signalAll(tree, 'SIGSTOP');
    tree = new Set([...tree, ...listProcessTree(rootPid)]);
  }
  signalAll(tree, 'SIGKILL');
}

/** @param {number} code */
function stop(code) {
  if (running?.pid) {
    killProcessTree(running.pid);
  }
  process.exit(code);
}

process.on('SIGHUP', () => stop(129));
process.on('SIGINT', () => stop(130));
process.on('SIGTERM', () => stop(143));

/**
 * Most CI shards only have app tests, so run one workspace at a time and give
 * each the cores rather than splitting them between workspaces.
 *
 * @param {string} filter
 * @returns {Promise<number>}
 */
function runWorkspaceTests(filter) {
  return new Promise((resolveStatus, reject) => {
    running = spawn(
      'pnpm',
      [
        '--recursive',
        '--workspace-concurrency=1',
        '--aggregate-output',
        '--reporter=append-only',
        '--no-sort',
        '--no-bail',
        '--no-include-workspace-root',
        '--filter',
        filter,
        '--if-present',
        'run',
        'test',
        '--ci',
        '--watch=false',
        '--passWithNoTests',
        '--watchman=false',
        '--colors',
        ...limitWorkers(args, {fallback: '75%'}),
      ],
      {
        stdio: 'inherit',
        env: {
          ...process.env,
          NODE_OPTIONS: limitHeap(process.env.NODE_OPTIONS),
          SENTRY_TEST_CI_PID: String(process.pid),
        },
      }
    );
    running.on('error', reject);
    running.on('close', status => resolveStatus(status ?? 1));
  });
}

const appStatus = await runWorkspaceTests('!./static/packages/*');

let packageStatus = 0;
// Only one CI shard runs standalone package tests. Local runs always include them.
if (
  !process.env.CI ||
  !process.env.CI_NODE_TOTAL ||
  !process.env.CI_NODE_INDEX ||
  process.env.CI_NODE_INDEX === '0'
) {
  packageStatus = await runWorkspaceTests('./static/packages/*');
}

process.exitCode = appStatus || packageStatus;
