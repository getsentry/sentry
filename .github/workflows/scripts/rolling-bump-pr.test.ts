import assert from 'node:assert/strict';
import {mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {
  BASE_BRANCH,
  branchFor,
  FILES,
  publishRollingBump,
  titleFor,
  type RollingBumpArgs,
} from './rolling-bump-pr.ts';

const PACKAGE = 'sentry-protos';
const BRANCH = branchFor(PACKAGE);

function botCommit(tree: string) {
  return {
    commit: {message: titleFor(PACKAGE, '0.131.0'), tree: {sha: tree}},
    parents: [{}],
  };
}

function mergeCommit(tree: string) {
  return {
    commit: {message: "Merge branch 'master' into bot/rolling-bump", tree: {sha: tree}},
    parents: [{}, {}],
  };
}

function writeWorkspace(): string {
  const dir = mkdtempSync(join(tmpdir(), 'rolling-bump-'));
  for (const path of FILES) {
    writeFileSync(join(dir, path), `${path} with the bump\n`);
  }
  return dir;
}

function makeGithub({
  newTree = 'new-tree',
  branchExists = true,
  openPrs = [] as number[],
  branchCommits = [botCommit('old-bump-tree')],
} = {}) {
  const calls: Array<[string, Record<string, unknown>]> = [];
  const record =
    <T>(name: string, result: (params: Record<string, unknown>) => T) =>
    async (params: Record<string, unknown>) => {
      calls.push([name, params]);
      return result(params);
    };
  const github = {
    rest: {
      git: {
        getCommit: record('getCommit', () => ({data: {tree: {sha: 'base-tree'}}})),
        createTree: record('createTree', () => ({data: {sha: newTree}})),
        createCommit: record('createCommit', () => ({data: {sha: 'new-commit'}})),
        updateRef: record('updateRef', () => {
          if (!branchExists) {
            throw Object.assign(new Error('Reference does not exist'), {status: 422});
          }
          return {};
        }),
        createRef: record('createRef', () => ({})),
      },
      repos: {
        compareCommits: record('compareCommits', () => ({
          data: {commits: branchCommits},
        })),
      },
      pulls: {
        list: record('list', () => ({data: openPrs.map(number => ({number}))})),
        create: record('create', () => ({data: {number: 999}})),
        update: record('update', () => ({})),
      },
    },
  } as unknown as RollingBumpArgs['github'];
  return {github, calls, names: () => calls.map(([name]) => name)};
}

const context = {repo: {owner: 'getsentry', repo: 'sentry'}, sha: 'master-sha'};
const warnings: string[] = [];
const core = {info: () => {}, warning: (message: string) => warnings.push(message)};

function run(github: RollingBumpArgs['github'], packageName = PACKAGE) {
  return publishRollingBump({
    github,
    context,
    core,
    packageName,
    version: '0.132.0',
    workspace: writeWorkspace(),
  });
}

describe('publishRollingBump', () => {
  it('rejects a package name that is not one, before any API call', async () => {
    const {github, calls} = makeGithub();
    await assert.rejects(run(github, '../master'), /not a package name/);
    assert.deepEqual(calls, []);
  });

  it('does nothing when the bump leaves master unchanged', async () => {
    const {github, names} = makeGithub({newTree: 'base-tree'});
    await run(github);
    assert.deepEqual(names(), ['getCommit', 'createTree']);
  });

  it('commits the bump on master and opens a PR', async () => {
    const {github, calls, names} = makeGithub();
    await run(github);

    assert.deepEqual(names(), [
      'getCommit',
      'createTree',
      'list',
      'createCommit',
      'updateRef',
      'create',
    ]);
    const params = Object.fromEntries(calls);
    assert.equal(params.createTree!.base_tree, 'base-tree');
    assert.deepEqual(
      (params.createTree!.tree as Array<{content: string; path: string}>).map(
        ({path, content}) => [path, content]
      ),
      FILES.map(path => [path, `${path} with the bump\n`])
    );
    assert.equal(params.list!.head, `getsentry:${BRANCH}`);
    assert.deepEqual(params.createCommit!.parents, ['master-sha']);
    assert.equal(params.createCommit!.message, 'ref: bump sentry-protos to 0.132.0');
    assert.deepEqual(
      {
        ref: params.updateRef!.ref,
        sha: params.updateRef!.sha,
        force: params.updateRef!.force,
      },
      {ref: `heads/${BRANCH}`, sha: 'new-commit', force: true}
    );
    assert.equal(params.create!.base, BASE_BRANCH);
    assert.equal(params.create!.head, BRANCH);
    assert.equal(params.create!.title, 'ref: bump sentry-protos to 0.132.0');
  });

  it('creates the branch when it does not exist yet', async () => {
    const {github, calls, names} = makeGithub({branchExists: false});
    await run(github);

    assert.deepEqual(names().slice(4, 6), ['updateRef', 'createRef']);
    assert.equal(Object.fromEntries(calls).createRef!.ref, `refs/heads/${BRANCH}`);
  });

  it('rebuilds the branch and retitles the open PR', async () => {
    const {github, calls, names} = makeGithub({openPrs: [123]});
    await run(github);

    assert.deepEqual(names(), [
      'getCommit',
      'createTree',
      'list',
      'compareCommits',
      'createCommit',
      'updateRef',
      'update',
    ]);
    const params = Object.fromEntries(calls);
    assert.equal(params.compareCommits!.base, 'master-sha');
    assert.equal(params.compareCommits!.head, BRANCH);
    assert.equal(params.update!.pull_number, 123);
    assert.equal(params.update!.title, 'ref: bump sentry-protos to 0.132.0');
  });

  it('leaves the open PR alone when its branch already has the bump', async () => {
    const {github, names} = makeGithub({
      openPrs: [123],
      branchCommits: [botCommit('new-tree')],
    });
    await run(github);

    assert.deepEqual(names(), ['getCommit', 'createTree', 'list', 'compareCommits']);
  });

  it('leaves the branch alone when someone pushed their own commit', async () => {
    warnings.length = 0;
    const {github, names} = makeGithub({
      openPrs: [123],
      branchCommits: [
        botCommit('old-bump-tree'),
        {
          commit: {
            message: 'fix: handle the removed proto field',
            tree: {sha: 'fix-tree'},
          },
          parents: [{}],
        },
        mergeCommit('merged-tree'),
      ],
    });
    await run(github);

    assert.deepEqual(names(), ['getCommit', 'createTree', 'list', 'compareCommits']);
    assert.equal(warnings.length, 1);
  });

  it('rebuilds the branch when master was merged into it', async () => {
    warnings.length = 0;
    const {github, names} = makeGithub({
      openPrs: [123],
      branchCommits: [botCommit('old-bump-tree'), mergeCommit('merged-tree')],
    });
    await run(github);

    assert.ok(names().includes('createCommit'));
    assert.ok(names().includes('update'));
    assert.equal(warnings.length, 0);
  });
});
