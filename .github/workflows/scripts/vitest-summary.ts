import fs from 'node:fs';
import path from 'node:path';

interface FileResult {
  assertionResults: Array<{status: string}>;
  name: string;
  status: string;
}

export interface Report {
  testResults: FileResult[];
}

export interface Shard {
  outcome: string;
  report?: Report;
}

export interface SummaryArgs {
  core: {summary: {addRaw: (text: string) => {write: () => Promise<unknown>}}};
  reportsDir: string;
  root: string;
  shards: number;
}

const ARTIFACT_NAME = /^vitest-report-(\d+)-(\w+)$/;

function count(statuses: string[]) {
  const passed = statuses.filter(status => status === 'passed').length;
  const failed = statuses.filter(status => status === 'failed').length;
  return {passed, failed, skipped: statuses.length - passed - failed};
}

// Vitest's JSON reporter marks a file "passed" even when every test in it was skipped.
function fileStatus(file: FileResult) {
  if (
    file.status === 'passed' &&
    file.assertionResults.length > 0 &&
    file.assertionResults.every(
      test => test.status !== 'passed' && test.status !== 'failed'
    )
  ) {
    return 'skipped';
  }
  return file.status;
}

export function formatSummary(
  shards: Map<number, Shard>,
  shardCount: number,
  root: string
): string {
  const files = [...shards.values()].flatMap(shard => shard.report?.testResults ?? []);
  const fileCounts = count(files.map(fileStatus));
  const testCounts = count(
    files.flatMap(file => file.assertionResults.map(test => test.status))
  );
  const shardNumbers = Array.from({length: shardCount}, (_, index) => index + 1);
  const missing = shardNumbers.filter(number => !shards.get(number)?.report);
  // The JSON report leaves out errors raised outside tests, which still fail the run.
  const failedOutsideFiles = shardNumbers.filter(number => {
    const shard = shards.get(number);
    return (
      shard?.report !== undefined &&
      shard.outcome === 'failure' &&
      !shard.report.testResults.some(file => file.status === 'failed')
    );
  });
  const failing = files
    .filter(file => file.status === 'failed')
    .map(file => path.relative(root, file.name))
    .sort();

  const lines = [
    '## Vitest',
    '',
    '| | Passed | Failed | Skipped |',
    '| --- | --- | --- | --- |',
    `| Files | ${fileCounts.passed} | ${fileCounts.failed} | ${fileCounts.skipped} |`,
    `| Tests | ${testCounts.passed} | ${testCounts.failed} | ${testCounts.skipped} |`,
    '',
  ];
  if (missing.length > 0) {
    lines.push(`No report from ${shardList(missing)}.`, '');
  }
  if (failedOutsideFiles.length > 0) {
    lines.push(
      `${capitalize(shardList(failedOutsideFiles))} failed with no failing file, such as from errors outside tests. See their logs.`,
      ''
    );
  }
  if (failing.length > 0) {
    lines.push(
      `### Failing files (${failing.length})`,
      '',
      ...failing.map(file => `- \`${file}\``),
      ''
    );
  }
  return lines.join('\n');
}

function shardList(numbers: number[]) {
  return `${numbers.length === 1 ? 'shard' : 'shards'} ${numbers.join(', ')}`;
}

function capitalize(text: string) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function readReport(file: string): Report | undefined {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch {
    return undefined;
  }
}

export function readShards(reportsDir: string): Map<number, Shard> {
  const shards = new Map<number, Shard>();
  if (!fs.existsSync(reportsDir)) {
    return shards;
  }
  for (const entry of fs.readdirSync(reportsDir)) {
    const match = ARTIFACT_NAME.exec(entry);
    if (!match) {
      continue;
    }
    shards.set(Number(match[1]), {
      outcome: match[2]!,
      report: readReport(path.join(reportsDir, entry, 'report.json')),
    });
  }
  return shards;
}

export async function summarizeVitestReports({
  core,
  reportsDir,
  root,
  shards,
}: SummaryArgs) {
  await core.summary.addRaw(formatSummary(readShards(reportsDir), shards, root)).write();
}
