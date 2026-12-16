import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {describe, it, type TestContext} from 'node:test';

import {
  formatSummary,
  readShards,
  type Report,
  type SummaryArgs,
  summarizeVitestReports,
} from './vitest-summary.ts';

const ROOT = '/work/sentry';

function report(...files: Array<[string, string, string[]]>): Report {
  return {
    testResults: files.map(([name, status, tests]) => ({
      name: `${ROOT}/${name}`,
      status,
      assertionResults: tests.map(test => ({status: test})),
    })),
  };
}

function writeArtifacts(
  t: TestContext,
  artifacts: Record<string, string | Report | undefined>
) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vitest-summary-'));
  t.after(() => fs.rmSync(dir, {recursive: true, force: true}));
  for (const [artifact, content] of Object.entries(artifacts)) {
    fs.mkdirSync(path.join(dir, artifact));
    if (content !== undefined) {
      fs.writeFileSync(
        path.join(dir, artifact, 'report.json'),
        typeof content === 'string' ? content : JSON.stringify(content)
      );
    }
  }
  return dir;
}

function fakeCore() {
  const summary: string[] = [];
  const core: SummaryArgs['core'] = {
    summary: {
      addRaw: text => {
        summary.push(text);
        return {write: async () => {}};
      },
    },
  };
  return {core, summary};
}

describe('formatSummary', () => {
  it('counts files and tests across shards and lists failing files when some fail', () => {
    const shards = new Map([
      [
        1,
        {
          outcome: 'failure',
          report: report(['static/b.spec.tsx', 'failed', ['passed', 'failed']]),
        },
      ],
      [
        2,
        {
          outcome: 'success',
          report: report(['static/a.spec.tsx', 'passed', ['passed', 'skipped']]),
        },
      ],
    ]);

    const summary = formatSummary(shards, 2, ROOT);

    assert.equal(
      summary,
      [
        '## Vitest',
        '',
        '| | Passed | Failed | Skipped |',
        '| --- | --- | --- | --- |',
        '| Files | 1 | 1 | 0 |',
        '| Tests | 2 | 1 | 1 |',
        '',
        '### Failing files (1)',
        '',
        '- `static/b.spec.tsx`',
        '',
      ].join('\n')
    );
  });

  it('counts a file as skipped when every test in it was skipped', () => {
    const shards = new Map([
      [
        1,
        {
          outcome: 'success',
          report: report(['static/a.spec.tsx', 'passed', ['skipped', 'todo']]),
        },
      ],
    ]);

    const summary = formatSummary(shards, 1, ROOT);

    assert.match(summary, /\| Files \| 0 \| 0 \| 1 \|/);
  });

  it('names the shards without a report when some are missing', () => {
    const shards = new Map([
      [
        2,
        {outcome: 'success', report: report(['static/a.spec.tsx', 'passed', ['passed']])},
      ],
      [3, {outcome: 'failure'}],
    ]);

    const summary = formatSummary(shards, 3, ROOT);

    assert.match(summary, /No report from shards 1, 3\./);
    assert.doesNotMatch(summary, /Failing files/);
  });

  it('names the shards that failed without a failing file when errors happen outside tests', () => {
    const shards = new Map([
      [
        1,
        {outcome: 'failure', report: report(['static/a.spec.tsx', 'passed', ['passed']])},
      ],
      [
        2,
        {outcome: 'failure', report: report(['static/b.spec.tsx', 'failed', ['failed']])},
      ],
      [
        3,
        {outcome: 'success', report: report(['static/c.spec.tsx', 'passed', ['passed']])},
      ],
    ]);

    const summary = formatSummary(shards, 3, ROOT);

    assert.match(summary, /Shard 1 failed with no failing file/);
  });
});

describe('readShards', () => {
  it('reads each shard artifact, treats a broken report as missing and ignores other folders when given a reports folder', t => {
    const dir = writeArtifacts(t, {
      'vitest-report-2-failure': report(['static/a.spec.tsx', 'passed', ['passed']]),
      'vitest-report-3-success': '{"testResults": [',
      'vitest-report-4': report(),
      other: report(),
    });

    const shards = readShards(dir);

    assert.deepEqual(
      [...shards.entries()].map(([number, shard]) => [
        number,
        shard.outcome,
        !!shard.report,
      ]),
      [
        [2, 'failure', true],
        [3, 'success', false],
      ]
    );
  });

  it('returns no shards when the folder does not exist', () => {
    const shards = readShards(path.join(os.tmpdir(), 'vitest-summary-missing'));

    assert.equal(shards.size, 0);
  });
});

describe('summarizeVitestReports', () => {
  it('writes the summary when given a reports folder', async t => {
    const dir = writeArtifacts(t, {
      'vitest-report-1-success': report(['static/a.spec.tsx', 'passed', ['passed']]),
    });
    const {core, summary} = fakeCore();

    await summarizeVitestReports({core, reportsDir: dir, root: ROOT, shards: 2});

    assert.equal(summary.length, 1);
    assert.match(summary[0]!, /\| Files \| 1 \| 0 \| 0 \|/);
    assert.match(summary[0]!, /No report from shard 2\./);
  });
});
