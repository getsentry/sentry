import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {describe, it} from 'node:test';

import config from '../../../decisionModelLinter.config.ts';

// the repo root, since the files these compare live in different trees
const ROOT = new URL('../../../', import.meta.url);

/**
 * The `api` rules tools/api_guidelines/decision_lint.py gives a code
 * Returns their names in decisionModelLinter.config.ts
 */
function codedRules(): string[] {
  const source = readFileSync(
    new URL('tools/api_guidelines/decision_lint.py', ROOT),
    'utf8'
  );
  const block = source.slice(source.indexOf('DECISION_LINT_RULES'));
  const names: string[] = [];
  for (const match of block
    .slice(0, block.indexOf('}'))
    .matchAll(/"(\w+)": ApiRule\.S\d+/g)) {
    names.push(match[1]!);
  }
  return names.sort();
}

describe('decisionModelLinter.config.ts', () => {
  it('gives every api rule a code in DECISION_LINT_RULES, and no other rule', () => {
    assert.deepEqual(codedRules(), Object.keys(config.suites.api.rules).sort());
  });

  it('runs every suite in decision-model-lint.yml', () => {
    const workflow = readFileSync(
      new URL('.github/workflows/decision-model-lint.yml', ROOT),
      'utf8'
    );
    const run: string[] = [];
    for (const match of workflow.matchAll(/--suite (\w+)/g)) {
      run.push(match[1]!);
    }

    assert.deepEqual(run.sort(), Object.keys(config.suites).sort());
  });
});
