import {spawn, spawnSync} from 'node:child_process';
import {resolve} from 'node:path';

import {buildArgv, limitHeap, limitWorkers, yargsOptions} from './jestLimits.js';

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

const limitedArgs = await limitWorkers(args, {fallback: '75%'});

let running = /** @type {import('node:child_process').ChildProcess | null} */ (null);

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
 * @param {string[]} options
 */
function pgrep(...options) {
  // macOS sandboxes block `ps`.
  const {stdout} = spawnSync('pgrep', options, {encoding: 'utf8'});
  return (stdout?.match(/\d+/g) ?? []).map(Number);
}

/**
 * pnpm starts the next workspace when a script is killed, so pause the whole tree
 * before killing any of it.
 *
 * @param {number} code
 */
function stop(code) {
  if (running?.pid) {
    signalAll([running.pid], 'SIGSTOP');
    // Once pnpm dies, its watchdog kills scripts that outlived their parent shell.
    const watchdogs = pgrep('-f', '-P', String(running.pid), 'kill -9 -');
    const tree = new Set([running.pid]);
    for (let size = 0; size !== tree.size;) {
      size = tree.size;
      signalAll(tree, 'SIGSTOP');
      for (const pid of pgrep('-P', [...tree].join())) {
        if (!watchdogs.includes(pid)) {
          tree.add(pid);
        }
      }
    }
    signalAll(tree, 'SIGKILL');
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
        ...limitedArgs,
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
