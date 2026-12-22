/**
 * Sets the `run-id` output to master's latest successful backend run with OpenAPI response
 * check reports the tools can read, or to an empty string when there's none, so a later step
 * can download them.
 *
 * Invoked from `.github/workflows/refresh-api-baseline.yml` and the response findings job in
 * `.github/workflows/backend.yml` via actions/github-script.
 */

// the report artifacts' name before the run id. The v2 is REPORT_VERSION in
// src/sentry/testutils/pytest/openapi_responses.py, so runs from before a change to the
// reports' shape don't match. Keep in sync with the name in backend.yml
export const REPORT_ARTIFACT_PREFIX = 'openapi-response-check-v2-';
// how many of master's latest successful backend runs to look through. Most have no reports,
// since a commit that only changes the frontend skips the backend tests
const MAX_RUNS = 30;
// the shard jobs' name, which github follows with the matrix values
const SHARD_JOB_NAME = 'backend test';

interface WorkflowRun {
  head_sha: string;
  id: number;
}

/**
 * The subset of the actions/github-script context we use, typed locally
 * because @actions/github isn't a repo dependency.
 */
export interface LatestResponseCheckRunArgs {
  context: {repo: {owner: string; repo: string}};
  core: {
    info: (message: string) => void;
    notice: (message: string) => void;
    setOutput: (name: string, value: string) => void;
  };
  github: {
    // a run's artifacts and jobs each grow with its shards, past one page of 100
    paginate: <T>(route: unknown, params: Record<string, unknown>) => Promise<T[]>;
    rest: {
      actions: {
        listJobsForWorkflowRun: unknown;
        listWorkflowRunArtifacts: unknown;
        listWorkflowRuns: (params: {
          branch: string;
          event: string;
          owner: string;
          per_page: number;
          repo: string;
          status: string;
          workflow_id: string;
        }) => Promise<{data: {workflow_runs: WorkflowRun[]}}>;
      };
    };
  };
  // whether every shard has to have uploaded its report. The baseline bot needs that, since a
  // missing shard's entries would read as fixed. A PR's findings only need some reports
  requireComplete: boolean;
}

/**
 * How many of `names` start with `prefix`
 * `names` the names to look through
 * `prefix` what they start with
 * Returns the count
 */
function countStartingWith(names: Array<{name: string}>, prefix: string): number {
  let count = 0;
  for (const {name} of names) {
    if (name.startsWith(prefix)) {
      count += 1;
    }
  }
  return count;
}

export async function setLatestResponseCheckRun({
  github,
  context,
  core,
  requireComplete,
}: LatestResponseCheckRunArgs): Promise<void> {
  const {data} = await github.rest.actions.listWorkflowRuns({
    ...context.repo,
    workflow_id: 'backend.yml',
    branch: 'master',
    event: 'push',
    status: 'success',
    per_page: MAX_RUNS,
  });

  for (const run of data.workflow_runs) {
    const artifacts = await github.paginate<{name: string}>(
      github.rest.actions.listWorkflowRunArtifacts,
      {...context.repo, run_id: run.id, per_page: 100}
    );
    const reports = countStartingWith(artifacts, REPORT_ARTIFACT_PREFIX);
    if (reports === 0) {
      continue;
    }

    if (requireComplete) {
      const jobs = await github.paginate<{name: string}>(
        github.rest.actions.listJobsForWorkflowRun,
        {...context.repo, run_id: run.id, filter: 'latest', per_page: 100}
      );
      // a shard whose schema didn't build writes no report
      const shards = countStartingWith(jobs, SHARD_JOB_NAME);
      if (reports !== shards) {
        core.info(
          `Skipped run ${run.id}: ${reports} of its ${shards} shards uploaded reports`
        );
        continue;
      }
    }

    core.info(`Using run ${run.id} on ${run.head_sha}, with ${reports} report artifacts`);
    core.setOutput('run-id', String(run.id));
    return;
  }

  core.notice(
    `None of master's last ${MAX_RUNS} successful backend runs has response check reports to use`
  );
  core.setOutput('run-id', '');
}
