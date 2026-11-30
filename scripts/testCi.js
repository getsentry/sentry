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

/**
 * In a terminal, killing pnpm leaves its scripts running. Kill parents first so pnpm
 * can't start the next workspace.
 *
 * @param {number} code
 */
function stop(code) {
  if (running?.pid) {
    const {stdout} = spawnSync('ps', ['-axo', 'pid=,ppid='], {encoding: 'utf8'});
    const processes = String(stdout)
      .split('\n')
      .map(line => line.trim().split(/\s+/).map(Number));
    const tree = new Set([running.pid]);
    for (const ancestor of tree) {
      for (const [pid, parent] of processes) {
        if (pid && parent === ancestor) {
          tree.add(pid);
        }
      }
    }
    for (const pid of tree) {
      try {
        process.kill(pid, 'SIGKILL');
      } catch {
        // It already exited.
      }
    }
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
