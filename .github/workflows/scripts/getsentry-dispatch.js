/**
 * List of workflows to dispatch to `getsentry`
 *
 * `pathFilterName` refers to the path filters in `.github/file-filters.yml` (`getsentry/paths-filter` action)
 *
 * TODO(billy): Refactor workflow files to be an enum so that we can integration test them. Otherwise if they are
 *              deleted/renamed in `getsentry`, this will fail
 */
const DISPATCHES = [
  {
    workflow: 'backend.yml',
    pathFilterName: 'backend_all',
    checkName: 'getsentry / backend',
    skippedTitle: 'No relevant tests (no relevant getsentry tests)',
  },
  {
    workflow: 'acceptance.yml',
    pathFilterName: 'gsapp',
    checkName: 'getsentry / acceptance',
    skippedTitle: 'No relevant tests (no related files changed)',
  },
];

const RETRY_DELAYS_MS = [5000, 15000, 30000, 60000];
const MAX_WORKFLOW_DISPATCH_INPUTS_LENGTH = 65_535;

async function withRetry({core, label, request}) {
  const maxAttempts = RETRY_DELAYS_MS.length + 1;
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      await request();
      return;
    } catch (err) {
      if (attempt === maxAttempts) {
        throw err;
      }
      const delay = RETRY_DELAYS_MS[attempt - 1];
      core.warning(
        `${label} failed (attempt ${attempt}/${maxAttempts}): ${err.message}. Retrying in ${delay / 1000}s...`
      );
      await new Promise(resolve => setTimeout(resolve, delay));
    }
  }
}

function dispatchWithRetry({github, core, workflow, inputs}) {
  return withRetry({
    core,
    label: `Dispatch for '${workflow}'`,
    request: () =>
      github.rest.actions.createWorkflowDispatch({
        owner: 'getsentry',
        repo: 'getsentry',
        workflow_id: workflow,
        ref: 'master',
        inputs,
      }),
  });
}

// A getsentry run for a skip would only start bookkeeping jobs to post this
// same check, so post it from here instead.
function reportSkippedWithRetry({github, context, core, checkName, title, headSha}) {
  const runUrl = `${context.serverUrl}/${context.repo.owner}/${context.repo.repo}/actions/runs/${context.runId}`;
  return withRetry({
    core,
    label: `Reporting '${checkName}' as skipped`,
    request: () =>
      github.rest.checks.create({
        owner: context.repo.owner,
        repo: context.repo.repo,
        name: checkName,
        head_sha: headSha,
        status: 'completed',
        conclusion: 'skipped',
        details_url: runUrl,
        output: {
          title,
          summary: `This PR changes no files that getsentry tests, so no getsentry workflow ran. [View the dispatch run](${runUrl})`,
        },
      }),
  });
}

export async function dispatch({
  github,
  context,
  core,
  fileChanges,
  mergeCommitSha,
  sentryChangedFiles,
  sentryPreviousFilenames,
  targetWorkflow,
}) {
  core.startGroup('Dispatching request to getsentry.');

  const dispatches =
    targetWorkflow !== undefined
      ? [
          DISPATCHES.find(d => d.workflow === targetWorkflow) ?? {
            workflow: targetWorkflow,
            pathFilterName: 'backend_all',
          },
        ]
      : DISPATCHES;

  await Promise.all(
    dispatches.map(({workflow, pathFilterName, checkName, skippedTitle}) => {
      const inputs = {
        pull_request_number: `${context.payload.pull_request.number}`, // needs to be string
        skip: `${fileChanges[pathFilterName] !== 'true'}`, // even though this is a boolean, it must be cast to a string

        // sentrySHA is the sha getsentry should run against.
        'sentry-sha': mergeCommitSha,
        // prSHA is the sha actions should post commit statuses too.
        'sentry-pr-sha': context.payload.pull_request.head.sha,

        // Changed files for selective testing. Empty string means full suite.
        'sentry-changed-files': sentryChangedFiles || '',
        'sentry-previous-filenames': sentryPreviousFilenames || '',
      };

      if (inputs.skip === 'true' && checkName) {
        core.info(`No changes for '${workflow}'; reporting '${checkName}' as skipped.`);
        return reportSkippedWithRetry({
          github,
          context,
          core,
          checkName,
          title: skippedTitle,
          headSha: inputs['sentry-pr-sha'],
        });
      }

      if (JSON.stringify(inputs).length > MAX_WORKFLOW_DISPATCH_INPUTS_LENGTH) {
        core.warning(
          `Inputs for '${workflow}' exceed GitHub's ` +
            `${MAX_WORKFLOW_DISPATCH_INPUTS_LENGTH}-character limit. ` +
            'Clearing changed-file lists so getsentry runs the full suite.'
        );
        inputs['sentry-changed-files'] = '';
        inputs['sentry-previous-filenames'] = '';
      }

      core.info(
        `Sending dispatch for '${workflow}':\n${JSON.stringify(inputs, null, 2)}`
      );

      return dispatchWithRetry({github, core, workflow, inputs});
    })
  );

  core.endGroup();
}
