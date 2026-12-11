/**
 * Keeps one open PR per package that pins it to its newest release, for
 * `.github/workflows/rolling-bump-version.yml`. That workflow runs
 * `tools.bump_version` first, so pyproject.toml and uv.lock on disk already
 * hold the bump. Each run rebuilds the bot branch on master, so a burst of
 * releases updates one PR instead of opening one per version. When someone
 * has pushed their own commit to the branch, it is left alone with a warning,
 * so the commit is not lost.
 */
import {readFileSync} from 'node:fs';

export const BASE_BRANCH = 'master';
export const FILES = ['pyproject.toml', 'uv.lock'];
const PACKAGE_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

interface Repo {
  owner: string;
  repo: string;
}

/**
 * The subset of the actions/github-script arguments we depend on. Typed locally
 * because @actions/github is not a repo dependency.
 */
export interface RollingBumpArgs {
  context: {repo: Repo; sha: string};
  core: {info: (message: string) => void; warning: (message: string) => void};
  github: {
    rest: {
      git: {
        createCommit: (
          params: Repo & {message: string; parents: string[]; tree: string}
        ) => Promise<{data: {sha: string}}>;
        createRef: (params: Repo & {ref: string; sha: string}) => Promise<unknown>;
        createTree: (
          params: Repo & {
            base_tree: string;
            tree: Array<{content: string; mode: '100644'; path: string; type: 'blob'}>;
          }
        ) => Promise<{data: {sha: string}}>;
        getCommit: (
          params: Repo & {commit_sha: string}
        ) => Promise<{data: {tree: {sha: string}}}>;
        updateRef: (
          params: Repo & {force: boolean; ref: string; sha: string}
        ) => Promise<unknown>;
      };
      repos: {
        compareCommits: (
          params: Repo & {base: string; head: string}
        ) => Promise<{
          data: {
            commits: Array<{
              commit: {message: string; tree: {sha: string}};
              parents: unknown[];
            }>;
          };
        }>;
      };
      pulls: {
        create: (
          params: Repo & {base: string; body: string; head: string; title: string}
        ) => Promise<{data: {number: number}}>;
        list: (
          params: Repo & {base: string; head: string; state: 'open'}
        ) => Promise<{data: Array<{number: number}>}>;
        update: (
          params: Repo & {body: string; pull_number: number; title: string}
        ) => Promise<unknown>;
      };
    };
  };
  packageName: string;
  version: string;
  workspace?: string;
}

export function branchFor(packageName: string): string {
  return `bot/rolling-bump/${packageName}`;
}

export function titleFor(packageName: string, version: string): string {
  return `ref: bump ${packageName} to ${version}`;
}

function bodyFor(packageName: string, version: string): string {
  return `Bumps \`${packageName}\` to ${version}, its newest release.

Each new \`${packageName}\` release rebuilds this branch on master and updates this PR, so there is one bump PR at a time. To fix up the bump by hand, push a commit here: the bot then leaves the branch alone until this PR is merged or closed.`;
}

async function forceUpdateBranch(
  github: RollingBumpArgs['github'],
  repo: Repo,
  branch: string,
  sha: string
): Promise<void> {
  try {
    await github.rest.git.updateRef({...repo, ref: `heads/${branch}`, sha, force: true});
  } catch (error) {
    // 422 is what GitHub returns when the ref doesn't exist yet
    if ((error as {status?: number}).status !== 422) {
      throw error;
    }
    await github.rest.git.createRef({...repo, ref: `refs/heads/${branch}`, sha});
  }
}

export async function publishRollingBump({
  github,
  context,
  core,
  packageName,
  version,
  workspace = '.',
}: RollingBumpArgs): Promise<void> {
  if (!PACKAGE_NAME.test(packageName)) {
    throw new Error(`not a package name: ${JSON.stringify(packageName)}`);
  }
  const repo = context.repo;
  const branch = branchFor(packageName);
  const title = titleFor(packageName, version);

  const {data: base} = await github.rest.git.getCommit({
    ...repo,
    commit_sha: context.sha,
  });
  const {data: tree} = await github.rest.git.createTree({
    ...repo,
    base_tree: base.tree.sha,
    tree: FILES.map(path => ({
      path,
      mode: '100644',
      type: 'blob',
      content: readFileSync(`${workspace}/${path}`, 'utf8'),
    })),
  });
  // Tree SHAs are content hashes, so an equal tree means the bump changed nothing.
  if (tree.sha === base.tree.sha) {
    core.info(`master already has ${packageName} ${version}, nothing to do`);
    return;
  }

  const {data: open} = await github.rest.pulls.list({
    ...repo,
    state: 'open',
    base: BASE_BRANCH,
    head: `${repo.owner}:${branch}`,
  });
  const pr = open[0];

  if (pr) {
    const {
      data: {commits},
    } = await github.rest.repos.compareCommits({
      ...repo,
      base: context.sha,
      head: branch,
    });
    // Merging master into the PR, such as with GitHub's "Update branch", adds
    // nothing the rebuild would lose, so merges don't count.
    const foreign = commits.filter(
      ({commit, parents}) =>
        parents.length < 2 && !commit.message.startsWith(titleFor(packageName, ''))
    );
    if (foreign.length > 0) {
      core.warning(
        `#${pr.number} has a commit that isn't a bot bump, so ${branch} is left alone`
      );
      return;
    }
    if (commits.at(-1)?.commit.tree.sha === tree.sha) {
      core.info(`#${pr.number} already has ${packageName} ${version}`);
      return;
    }
  }

  const {data: commit} = await github.rest.git.createCommit({
    ...repo,
    message: title,
    tree: tree.sha,
    parents: [context.sha],
  });
  await forceUpdateBranch(github, repo, branch, commit.sha);
  core.info(`pushed ${commit.sha} to ${branch}`);

  const body = bodyFor(packageName, version);
  if (pr) {
    await github.rest.pulls.update({...repo, pull_number: pr.number, title, body});
    core.info(`updated #${pr.number}`);
    return;
  }
  const {data: created} = await github.rest.pulls.create({
    ...repo,
    base: BASE_BRANCH,
    head: branch,
    title,
    body,
  });
  core.info(`opened #${created.number}`);
}
