/**
 * Locks issues and pull requests that closed and then had no activity.
 *
 * Invoked from `.github/workflows/lock.yml` via actions/github-script.
 */
import {setTimeout as sleep} from 'node:timers/promises';

const INACTIVE_DAYS = 15;
const DAY_MS = 24 * 60 * 60 * 1000;

// One search page per type and run. A backlog drains over the next runs.
const MAX_PER_TYPE = 100;

// GitHub allows about 80 writes a minute before its secondary rate limit.
const PAUSE_MS = 1000;

interface LockThreadsArgs {
  context: {repo: {owner: string; repo: string}};
  core: {info: (message: string) => void};
  github: {
    rest: {
      issues: {
        lock: (params: {
          issue_number: number;
          owner: string;
          repo: string;
        }) => Promise<unknown>;
      };
      search: {
        issuesAndPullRequests: (params: {
          order: 'desc';
          per_page: number;
          q: string;
          sort: 'updated';
        }) => Promise<{data: {items: Array<{number: number}>; total_count: number}}>;
      };
    };
  };
  pauseMs?: number;
}

export async function lockThreads({
  github,
  context,
  core,
  pauseMs = PAUSE_MS,
}: LockThreadsArgs) {
  const {owner, repo} = context.repo;
  const cutoff = new Date(Date.now() - INACTIVE_DAYS * DAY_MS).toISOString();

  for (const type of ['issue', 'pull-request']) {
    const {data} = await github.rest.search.issuesAndPullRequests({
      q: `repo:${owner}/${repo} is:${type} is:closed is:unlocked updated:<${cutoff}`,
      sort: 'updated',
      order: 'desc',
      per_page: MAX_PER_TYPE,
    });

    for (const {number} of data.items) {
      await github.rest.issues.lock({owner, repo, issue_number: number});
      await sleep(pauseMs);
    }

    core.info(`${type}: locked ${data.items.length} of ${data.total_count}`);
  }
}
