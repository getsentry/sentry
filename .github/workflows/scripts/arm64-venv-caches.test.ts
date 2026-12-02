import assert from 'node:assert/strict';
import {readdirSync, readFileSync} from 'node:fs';
import {describe, it} from 'node:test';

import {parse} from 'yaml';

const github = new URL('../../', import.meta.url);

type Step = {uses?: string; with?: Record<string, string>};
type Inputs = Record<string, {default?: string}>;

function read(path: string) {
  return parse(readFileSync(new URL(path, github), 'utf8'));
}

function setupVenvSteps(steps: Step[] = []) {
  return steps.filter(step => step.uses?.startsWith('getsentry/action-setup-venv@'));
}

function installCmd(step: Step, inputs: Inputs = {}) {
  return (step.with?.['install-cmd'] ?? '').replace(
    /\$\{\{\s*inputs\.([\w-]+)\s*\}\}/g,
    (_, name: string) => inputs[name]?.default ?? ''
  );
}

function consumerInstallCmds() {
  const cmds = new Set<string>();
  for (const name of readdirSync(new URL('workflows/', github))) {
    if (!name.endsWith('.yml') || name === 'arm64-venv-caches.yml') continue;
    const workflow = read(`workflows/${name}`);
    for (const job of Object.values<{steps?: Step[]}>(workflow.jobs ?? {})) {
      for (const step of setupVenvSteps(job.steps)) cmds.add(installCmd(step));
    }
  }
  for (const name of readdirSync(new URL('actions/', github))) {
    const action = read(`actions/${name}/action.yml`);
    for (const step of setupVenvSteps(action.runs?.steps)) {
      cmds.add(installCmd(step, action.inputs));
    }
  }
  // A venv with no packages installs in a second and is not worth an entry.
  cmds.delete('echo');
  return cmds;
}

describe('arm64-venv-caches.yml', () => {
  it('saves a venv for each install-cmd that other jobs use', () => {
    const workflow = read('workflows/arm64-venv-caches.yml');
    const warmed = new Set<string>(workflow.jobs.venv.strategy.matrix['install-cmd']);
    assert.deepEqual(warmed, consumerInstallCmds());
  });
});
