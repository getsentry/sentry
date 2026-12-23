import assert from 'node:assert/strict';
import {execFile, spawn, spawnSync} from 'node:child_process';
import {
  chmodSync,
  copyFileSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  realpathSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs';
import os, {tmpdir} from 'node:os';
import path from 'node:path';
import {test} from 'node:test';
import {setTimeout as delay} from 'node:timers/promises';
import {fileURLToPath} from 'node:url';
import {promisify} from 'node:util';

import {getLocalWorkerLimit} from './jestLimits.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const exec = promisify(execFile);

async function loadJestLimits(
  githubActions: 'true' | 'false'
): Promise<typeof import('./jestLimits.js')> {
  const previous = process.env.GITHUB_ACTIONS;
  process.env.GITHUB_ACTIONS = githubActions;
  try {
    return await import(`./jestLimits.js?GITHUB_ACTIONS=${githubActions}`);
  } finally {
    if (previous === undefined) {
      delete process.env.GITHUB_ACTIONS;
    } else {
      process.env.GITHUB_ACTIONS = previous;
    }
  }
}

function fixture(t: {after: (cleanup: () => void) => void}) {
  const directory = realpathSync(mkdtempSync(path.join(tmpdir(), 'workspace-test-ci-')));
  t.after(() => rmSync(directory, {recursive: true, force: true}));
  const write = (file: string, contents: string) => {
    mkdirSync(path.dirname(path.join(directory, file)), {recursive: true});
    writeFileSync(path.join(directory, file), contents);
  };
  const copy = (file: string) => {
    mkdirSync(path.dirname(path.join(directory, file)), {recursive: true});
    copyFileSync(path.join(root, file), path.join(directory, file));
  };
  // Without this, pnpm's global version runs instead of the repo's.
  const {packageManager} = JSON.parse(
    readFileSync(path.join(root, 'package.json'), 'utf8')
  );
  write('package.json', JSON.stringify({private: true, type: 'module', packageManager}));
  for (const dependency of [
    '@swc-contrib/mut-cjs-exports',
    '@swc/jest',
    'jest-canvas-mock',
  ]) {
    const target = path.join(directory, 'node_modules', dependency);
    mkdirSync(path.dirname(target), {recursive: true});
    symlinkSync(path.join(root, 'node_modules', dependency), target);
  }
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    CI: '',
    CI_NODE_TOTAL: '',
    CI_NODE_INDEX: '',
    GITHUB_ACTIONS: 'true',
    NODE_TEST_CONTEXT: undefined,
  };
  return {directory, write, copy, env};
}

test('CI runner discovers workspace scripts, forwards arguments, and returns failures', t => {
  const {directory, write, env} = fixture(t);
  const capture = path.join(directory, 'args.json');
  write(
    'bin/pnpm',
    `#!${process.execPath}\nimport {writeFileSync} from 'node:fs';\nwriteFileSync(${JSON.stringify(capture)}, JSON.stringify(process.argv.slice(2)));\nprocess.exit(7);\n`
  );
  // Use an executable fake pnpm without running any workspace suites.
  chmodSync(path.join(directory, 'bin/pnpm'), 0o755);
  const result = spawnSync(
    process.execPath,
    [
      path.join(root, 'scripts/testCi.js'),
      '--forceExit',
      '--testResultsProcessor',
      './tests/js/test-balancer/resultsProcessor.ts',
      'components/avatar.spec.tsx',
    ],
    {cwd: directory, env: {...env, PATH: path.join(directory, 'bin') + ':' + env.PATH}}
  );
  assert.equal(result.status, 7, result.stderr?.toString());
  const args: string[] = JSON.parse(readFileSync(capture, 'utf8'));
  assert.ok(args.includes('--recursive'));
  assert.ok(args.includes('--no-include-workspace-root'));
  assert.ok(args.includes('--if-present'));
  assert.ok(args.includes('--no-bail'));
  assert.ok(args.includes('--watch=false'));
  assert.equal(args[args.indexOf('--filter') + 1], './static/packages/*');
  assert.deepEqual(args.slice(-4), [
    '--forceExit',
    '--testResultsProcessor',
    path.join(directory, 'tests/js/test-balancer/resultsProcessor.ts'),
    'components/avatar.spec.tsx',
  ]);

  const inline = spawnSync(
    process.execPath,
    [
      path.join(root, 'scripts/testCi.js'),
      '--testResultsProcessor=./tests/js/test-balancer/resultsProcessor.ts',
    ],
    {cwd: directory, env: {...env, PATH: path.join(directory, 'bin') + ':' + env.PATH}}
  );
  assert.equal(inline.status, 7, inline.stderr?.toString());
  const inlineArgs: string[] = JSON.parse(readFileSync(capture, 'utf8'));
  assert.equal(
    inlineArgs.at(-1),
    '--testResultsProcessor=' +
      path.join(directory, 'tests/js/test-balancer/resultsProcessor.ts')
  );
});

test('CI runner runs app workspaces on every shard and standalone workspaces once', t => {
  const {directory, write, env} = fixture(t);
  const capture = path.join(directory, 'runs.jsonl');
  write(
    'bin/pnpm',
    `#!${process.execPath}
import {appendFileSync} from 'node:fs';
const args = process.argv.slice(2);
appendFileSync(${JSON.stringify(capture)}, JSON.stringify(args) + '\\n');
const packageRun = args[args.indexOf('--filter') + 1] === './static/packages/*';
process.exit(Number(packageRun ? process.env.PACKAGE_TEST_STATUS ?? 0 : process.env.APP_TEST_STATUS ?? 0));
`
  );
  chmodSync(path.join(directory, 'bin/pnpm'), 0o755);
  const cases = [
    {ci: '', total: '', shard: '', standalone: true},
    {ci: 'true', total: '2', shard: '0', standalone: true},
    {ci: 'true', total: '2', shard: '1', standalone: false},
    {ci: 'true', total: '', shard: '', standalone: true},
    {ci: 'true', total: '2', shard: '', standalone: true},
  ];
  for (const {ci, total, shard, standalone} of cases) {
    rmSync(capture, {force: true});
    const result = spawnSync(process.execPath, [path.join(root, 'scripts/testCi.js')], {
      cwd: directory,
      env: {
        ...env,
        PATH: path.join(directory, 'bin') + ':' + env.PATH,
        CI: ci,
        CI_NODE_TOTAL: total,
        CI_NODE_INDEX: shard,
      },
    });
    assert.equal(result.status, 0, result.stderr?.toString());
    const runs: string[][] = readFileSync(capture, 'utf8')
      .trim()
      .split('\n')
      .map(line => JSON.parse(line));
    assert.deepEqual(
      runs.map(args => args[args.indexOf('--filter') + 1]),
      ['!./static/packages/*', ...(standalone ? ['./static/packages/*'] : [])]
    );
    for (const args of runs) {
      assert.ok(args.includes('--workspace-concurrency=1'));
      assert.ok(args.includes('--maxWorkers=75%'));
      assert.ok(args.includes('--aggregate-output'));
    }
  }

  for (const status of [{APP_TEST_STATUS: '7'}, {PACKAGE_TEST_STATUS: '7'}]) {
    rmSync(capture);
    const failed = spawnSync(process.execPath, [path.join(root, 'scripts/testCi.js')], {
      cwd: directory,
      env: {...env, ...status, PATH: path.join(directory, 'bin') + ':' + env.PATH},
    });
    assert.equal(failed.status, 7, failed.stderr?.toString());
    assert.equal(readFileSync(capture, 'utf8').trim().split('\n').length, 2);
  }
});

test('CI runner executes repository-relative file selections in workspace directories', async t => {
  const {directory, write, env} = fixture(t);
  const jest = fileURLToPath(import.meta.resolve('jest/bin/jest'));
  write('jest.cjs', `require(${JSON.stringify(jest)});`);
  write('pnpm-workspace.yaml', 'packages:\n  - packages/*\nverifyDepsBeforeRun: false\n');
  for (const workspace of ['selected', 'other']) {
    write(
      `packages/${workspace}/package.json`,
      JSON.stringify({
        name: workspace,
        private: true,
        scripts: {test: 'node ../../jest.cjs'},
        jest: {testEnvironment: 'node', transform: {}},
      })
    );
    write(
      `packages/${workspace}/unrelated.test.cjs`,
      "test('unrelated', () => { throw new Error('unselected test ran'); });"
    );
  }
  const source = 'packages/selected/source file.cjs';
  const selected = 'packages/selected/selected.test.cjs';
  const marker = path.join(directory, 'ran');
  const processorMarker = path.join(directory, 'processed');
  write(
    'processor.cjs',
    `module.exports = results => {
      if (results.numPassedTests) {
        require('node:fs').writeFileSync(${JSON.stringify(processorMarker)}, 'processed');
      }
      return results;
    };`
  );
  write(source, 'module.exports = 42;');
  write(
    selected,
    `const {writeFileSync} = require('node:fs');
     const value = require('./source file.cjs');
     test(${JSON.stringify(source)}, () => {
       expect(value).toBe(42);
       expect(process.cwd()).toBe(${JSON.stringify(path.join(directory, 'packages/selected'))});
       writeFileSync(${JSON.stringify(marker)}, 'executed');
     });`
  );
  const cases = [
    ['--findRelatedTests', source, '--testNamePattern', source],
    [source, '--findRelatedTests', '-t', source],
    ['--findRelatedTests', '--testNamePattern=' + source, '--', source],
    ['--find-related-tests', source, '--test-results-processor', './processor.cjs'],
    [
      '--findRelatedTests',
      '--testNamePattern',
      source,
      '--testPathIgnorePatterns',
      'unrelated',
      'ignored',
      '--',
      source,
    ],
    ['--runTestsByPath', selected, '--testNamePattern', source],
    [selected, '--runTestsByPath', '-t', source],
    ['--runTestsByPath', '--testNamePattern=' + source, '--', selected],
    ['--run-tests-by-path', selected, '--test-results-processor=./processor.cjs'],
    ['selected\\.test\\.cjs$', '--testNamePattern', source],
    ['--findRelatedTests=false', 'selected\\.test\\.cjs$', '--testNamePattern', source],
    ['--runTestsByPath=false', 'selected\\.test\\.cjs$', '--testNamePattern', source],
  ];
  for (const args of cases) {
    await t.test(args.join(' '), async () => {
      const result = await exec(
        process.execPath,
        [path.join(root, 'scripts/testCi.js'), ...args],
        {cwd: directory, env}
      );
      assert.equal(readFileSync(marker, 'utf8'), 'executed', result.stdout);
      rmSync(marker);
      if (args.some(arg => arg.startsWith('--test-results-processor'))) {
        assert.equal(readFileSync(processorMarker, 'utf8'), 'processed');
        rmSync(processorMarker);
      }
    });
  }
});

test('standalone package configs discover tests only on shard zero', async t => {
  const {directory, copy, env} = fixture(t);
  copy('scripts/jestSingleShard.js');
  for (const [name, pattern] of [
    ['icons', '<rootDir>/src/**/*.spec.tsx'],
    ['scraps', '<rootDir>/src/**/*.spec.{ts,tsx}'],
  ]) {
    const config = `static/packages/${name}/jest.config.mjs`;
    copy(config);
    const source = `import config from ${JSON.stringify(path.join(directory, config))}; process.stdout.write(JSON.stringify(config.testMatch));`;
    for (const shard of ['', '0', '1']) {
      const result = await exec(process.execPath, ['--input-type=module', '-e', source], {
        env: {...env, CI: shard ? 'true' : '', CI_NODE_TOTAL: '2', CI_NODE_INDEX: shard},
      });
      assert.deepEqual(JSON.parse(result.stdout), [
        shard === '1' ? '<rootDir>/__no_tests_for_this_shard__' : pattern,
      ]);
    }
  }
});

test('scoped workspaces preserve the global shard assignment with and without history', async t => {
  const {directory, write, copy, env} = fixture(t);
  copy('tests/js/createJestConfig.ts');
  const workspaces = [
    'static/app',
    'static/gsApp',
    'static/gsAdmin',
    'static/oxlint/eslintPluginSentry',
    'static/oxlint/eslintPluginScraps',
    'tests/js',
  ];
  const files = workspaces.map(workspace => '/' + workspace + '/example.spec.ts');
  write('jest-test-files.json', JSON.stringify(files.map(file => directory + file)));
  const source = `
    import {createJestConfig} from './tests/js/createJestConfig.ts';
    const config = createJestConfig();
    const workspaces = ${JSON.stringify(workspaces)};
    const files = ${JSON.stringify(files)};
    const matches = Object.fromEntries(workspaces.map(workspace => {
      const scoped = createJestConfig(workspace);
      const selected = files.filter(file =>
        scoped.testMatch.includes('<rootDir>' + file) &&
        !scoped.testPathIgnorePatterns.some(pattern => new RegExp(pattern.replace('<rootDir>', ${JSON.stringify(directory)})).test(${JSON.stringify(directory)} + file))
      );
      return [workspace, selected];
    }));
    process.stdout.write(JSON.stringify({global: config.testMatch, matches}));
  `;
  for (const history of [false, true]) {
    if (history) {
      write(
        'tests/js/test-balancer/jest-balance.json',
        JSON.stringify({
          ...Object.fromEntries(files.map(file => [file, 1000])),
          '/static/packages/icons/unbalanced.spec.tsx': 1_000_000,
        })
      );
    }
    const seen: string[] = [];
    const shardSizes: number[] = [];
    for (const shard of ['0', '1']) {
      const result = await exec(process.execPath, ['--input-type=module', '-e', source], {
        cwd: directory,
        env: {...env, CI: 'true', CI_NODE_TOTAL: '2', CI_NODE_INDEX: shard},
      });
      const data: {global: string[]; matches: Record<string, string[]>} = JSON.parse(
        result.stdout
      );
      const selected = Object.values(data.matches).flat();
      assert.deepEqual(
        selected.map(file => '<rootDir>' + file).sort(),
        data.global.toSorted()
      );
      for (const [workspace, matches] of Object.entries(data.matches)) {
        assert.ok(matches.every(file => file.startsWith('/' + workspace + '/')));
      }
      shardSizes.push(selected.length);
      seen.push(...selected);
    }
    assert.deepEqual(shardSizes, [3, 3]);
    assert.deepEqual(seen.sort(), files.toSorted());
  }
});

test('an empty shard does not fall back to running all workspace tests', async t => {
  const {directory, write, copy, env} = fixture(t);
  copy('tests/js/createJestConfig.ts');
  write('jest-test-files.json', JSON.stringify([directory + '/static/app/one.spec.ts']));
  const result = await exec(
    process.execPath,
    [
      '--input-type=module',
      '-e',
      `import {createJestConfig} from './tests/js/createJestConfig.ts'; process.stdout.write(JSON.stringify(createJestConfig('static/app').testMatch));`,
    ],
    {cwd: directory, env: {...env, CI: 'true', CI_NODE_TOTAL: '2', CI_NODE_INDEX: '1'}}
  );
  assert.deepEqual(JSON.parse(result.stdout), ['<rootDir>/__no_tests_for_this_shard__']);

  write('jest-test-files.json', '[]');
  for (const history of [false, true]) {
    if (history) {
      write('tests/js/test-balancer/jest-balance.json', '{}');
    }
    const empty = await exec(
      process.execPath,
      [
        '--input-type=module',
        '-e',
        `import {createJestConfig} from './tests/js/createJestConfig.ts'; process.stdout.write(JSON.stringify(createJestConfig('static/app').testMatch));`,
      ],
      {cwd: directory, env: {...env, CI: 'true', CI_NODE_TOTAL: '2', CI_NODE_INDEX: '0'}}
    );
    assert.deepEqual(JSON.parse(empty.stdout), ['<rootDir>/__no_tests_for_this_shard__']);
  }
});

test('parallel workspace reports retain repository paths and combine with the previous balance', async t => {
  const {directory, write, copy, env} = fixture(t);
  copy('tests/js/test-balancer/resultsProcessor.ts');
  copy('tests/js/test-balancer/combine.ts');
  copy('tests/js/test-balancer/smoothBalance.ts');
  const workspaces = ['static/app', 'static/gsApp'];
  await Promise.all(
    workspaces.map(async workspace => {
      write(workspace + '/example.spec.ts', '');
      const processor = path.join(
        directory,
        'tests/js/test-balancer/resultsProcessor.ts'
      );
      const source = `
        import writeReport from ${JSON.stringify(processor)};
        writeReport({testResults: [
          {testFilePath: ${JSON.stringify(path.join(directory, workspace, 'example.spec.ts'))}, numFailingTests: 0, perfStats: {runtime: 123}},
          {testFilePath: ${JSON.stringify(path.join(directory, workspace, 'failed.spec.ts'))}, numFailingTests: 1, perfStats: {runtime: 999}},
          {testFilePath: ${JSON.stringify(path.join(directory, workspace, 'crashed.spec.ts'))}, numFailingTests: 0, perfStats: {runtime: 0}, testExecError: {message: 'Cannot find module'}}
        ]});
      `;
      await exec(process.execPath, ['--input-type=module', '-e', source], {
        cwd: path.join(directory, workspace),
        env,
      });
    })
  );
  const reportDirectory = path.join(directory, '.artifacts/jest-balance');
  assert.equal(readdirSync(reportDirectory).length, 2);
  for (const workspace of workspaces) {
    const filename = encodeURIComponent(workspace) + '.json';
    assert.deepEqual(
      JSON.parse(readFileSync(path.join(reportDirectory, filename), 'utf8')),
      {['/' + workspace + '/example.spec.ts']: 123}
    );
    write(
      'artifacts/jest-balance-0/' + filename,
      readFileSync(path.join(reportDirectory, filename), 'utf8')
    );
  }
  // failed.spec.ts still exists but reported no duration, because it failed.
  write('static/app/failed.spec.ts', '');
  write(
    'previous-balance/jest-balance.json',
    JSON.stringify({
      '/static/app/example.spec.ts': 321,
      '/static/app/failed.spec.ts': 400,
      '/static/app/deleted.spec.ts': 500,
    })
  );
  await exec(
    process.execPath,
    [
      'tests/js/test-balancer/combine.ts',
      'artifacts',
      'previous-balance/jest-balance.json',
    ],
    {cwd: directory, env}
  );
  assert.deepEqual(
    JSON.parse(readFileSync(path.join(directory, 'jest-balance.json'), 'utf8')),
    {
      '/static/app/example.spec.ts': 222,
      '/static/app/failed.spec.ts': 400,
      '/static/gsApp/example.spec.ts': 123,
    }
  );
});

const gigabyte = 1024 ** 3;

test('local runs limit workers by memory, cores, and the last requested value', async t => {
  const {limitWorkers} = await loadJestLimits('false');
  const machine = {cores: 14, memory: 36 * gigabyte};
  const roomy = {cores: 10, memory: 64 * gigabyte};
  const cases = [
    {args: [], expected: 4},
    {args: ['a.spec.tsx'], expected: 4},
    {args: ['--maxWorkers=75%', '--maxWorkers=2'], expected: 2},
    {args: ['--coverageReporters=text', '-w', '50', 'a.spec.tsx'], expected: 4},
    {args: ['-uw', '1'], expected: 1},
    {args: ['--maxWorkers=nope'], expected: 4},
    {args: ['--no-maxWorkers'], expected: 4},
    {args: ['--maxWorkers=4', '--no-maxWorkers'], expected: 4},
    {args: ['--maxWorkers=5%'], expected: 1},
    {args: ['--runInBand', 'false'], expected: 4},
    {args: ['--', '-i'], expected: 4},
    {args: [], ...roomy, expected: 7},
    {args: ['--watch'], ...roomy, expected: 5},
    {args: ['--watch', '--watch=false'], ...roomy, expected: 7},
    {args: ['--watch', '--maxWorkers=6'], ...roomy, expected: 6},
  ];

  let current = machine;
  t.mock.method(os, 'availableParallelism', () => current.cores);
  t.mock.method(os, 'totalmem', () => current.memory);

  assert.equal(getLocalWorkerLimit({cores: 2, memory: 128 * gigabyte}), 1);
  assert.equal(getLocalWorkerLimit({cores: 14, memory: 4 * gigabyte}), 1);
  for (const {args, expected, ...overrides} of cases) {
    current = {...machine, ...overrides};
    assert.deepEqual(await limitWorkers(args), [`--maxWorkers=${expected}`, ...args]);
  }
  current = machine;
  for (const args of [['--runInBand'], ['-iu'], ['-it', 'name'], ['--bogus']]) {
    assert.deepEqual(await limitWorkers(args, {fallback: '75%'}), args);
  }
});

test('GitHub Actions keeps its worker and heap settings', async () => {
  const {limitHeap, limitWorkers} = await loadJestLimits('true');

  assert.deepEqual(await limitWorkers([]), []);
  assert.deepEqual(await limitWorkers([], {fallback: '75%'}), ['--maxWorkers=75%']);
  assert.deepEqual(await limitWorkers(['-w', '50%'], {fallback: '75%'}), ['-w', '50%']);
  assert.equal(limitHeap('--max-old-space-size=5120'), '--max-old-space-size=5120');
});

test('local runs override the heap limit in NODE_OPTIONS', async () => {
  const {limitHeap} = await loadJestLimits('false');

  assert.equal(limitHeap(''), '--max-old-space-size=2048');
  assert.equal(
    limitHeap('--max-old-space-size=5120 --inspect-brk'),
    '--max-old-space-size=5120 --inspect-brk --max-old-space-size=2048'
  );
});

const runnerScript = path.join(root, 'scripts/testCi.js');

for (const {name, command, signal, signalRunner, exitsWithRunner} of [
  {
    name: 'the runner',
    command: ['node', runnerScript],
    signal: 'SIGHUP',
    signalRunner: true,
  },
  {
    name: 'the runner in a terminal',
    // The shell keeps the terminal open. Closing it would stop the scripts.
    command: [
      'python3',
      '-c',
      'import pty, sys; pty.spawn(["sh", "-c", "node \\"$0\\"; sleep 10", sys.argv[1]])',
      runnerScript,
    ],
    signal: 'SIGINT',
    signalRunner: true,
  },
  {
    name: 'the outer pnpm',
    command: ['pnpm', 'run', 'test-ci'],
    signal: 'SIGTERM',
    signalRunner: false,
    // pnpm stops tracking a script once its shell exits, so only test.mjs's own check catches it.
    exitsWithRunner: true,
  },
]) {
  test(`stopping ${name} leaves no workspace scripts running`, async t => {
    const {directory, write, env} = fixture(t);
    const log = path.join(directory, 'pids');
    const packageJson = JSON.parse(
      readFileSync(path.join(directory, 'package.json'), 'utf8')
    );
    write(
      'package.json',
      JSON.stringify({...packageJson, scripts: {'test-ci': `node "${runnerScript}"`}})
    );
    write(
      'pnpm-workspace.yaml',
      'packages:\n  - packages/*\nverifyDepsBeforeRun: false\n'
    );
    // Some pnpm launchers, including the one in CI, don't forward signals to pnpm.
    const {stdout: pnpmPath} = await exec('pnpm', ['exec', 'printenv', 'npm_execpath'], {
      cwd: directory,
      env,
    });
    env.PATH = `${path.dirname(pnpmPath)}:${env.PATH}`;
    // Ignoring SIGTERM means only a SIGKILL from the runner stops the script.
    const script = `process.on('SIGTERM', () => {}); require('node:fs').appendFileSync('../../pids', process.pid + ' ' + process.env.SENTRY_TEST_CI_PID + '\\n');${exitsWithRunner ? ' setInterval(() => { try { process.kill(Number(process.env.SENTRY_TEST_CI_PID), 0); } catch { process.exit(); } }, 100);' : ''} setTimeout(() => {}, 20000);`;
    for (const workspace of ['first', 'second']) {
      write(
        `packages/${workspace}/package.json`,
        JSON.stringify({
          name: workspace,
          private: true,
          scripts: {test: `node -e "${script}" --`},
        })
      );
    }
    const child = spawn(command[0]!, command.slice(1), {
      cwd: directory,
      detached: true,
      env,
      stdio: 'ignore',
    });
    const readLog = () =>
      existsSync(log)
        ? readFileSync(log, 'utf8')
            .trim()
            .split('\n')
            .filter(Boolean)
            .map(line => line.split(' ').map(Number))
        : [];
    const countRunning = () =>
      readLog().filter(([pid]) => {
        try {
          return process.kill(pid!, 0);
        } catch {
          return false;
        }
      }).length;
    t.after(() => child.kill('SIGKILL'));
    for (let attempt = 0; attempt < 200 && !readLog().length; attempt++) {
      await delay(50);
    }
    assert.equal(countRunning(), 1);
    // pnpm starts a script before it can relay signals to it or watch it.
    await delay(500);

    process.kill(signalRunner ? readLog()[0]![1]! : child.pid!, signal);
    await delay(2000);
    for (let attempt = 0; attempt < 40 && countRunning(); attempt++) {
      await delay(200);
    }

    const pids = readLog().map(([pid]) => pid);
    const {stdout} = spawnSync(
      'ps',
      ['-o', 'pid,ppid,pgid,stat,args', '-p', pids.join()],
      {encoding: 'utf8'}
    );
    assert.equal(countRunning(), 0, `Still running:\n${stdout}`);
  });
}
