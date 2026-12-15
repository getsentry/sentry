/**
 * Adds the @sentry/api changelog label to a PR that changes the public spec or
 * the RPC schema, and removes it from a PR that no longer does.
 *
 * openapi.yml releases @sentry/api when these schemas change, but the changes
 * come from backend files outside static/packages/api, so Craft leaves them out
 * of the package's changelog. `changelog.includeLabels` in .craft.yml puts
 * labelled PRs back in.
 *
 * Invoked via actions/github-script from the api-changelog-label job in
 * `.github/workflows/openapi-diff.yml`.
 */
import {readFileSync} from 'node:fs';
import {join} from 'node:path';

interface Repo {
  owner: string;
  repo: string;
}

/**
 * The subset of the actions/github-script arguments we use, typed locally
 * because @actions/github isn't a repo dependency.
 */
export interface SyncArgs {
  context: {
    payload: {pull_request: {labels: Array<{name: string}>; number: number}};
    repo: Repo;
  };
  core: {info: (message: string) => void};
  github: {
    rest: {
      issues: {
        addLabels: (
          params: Repo & {issue_number: number; labels: string[]}
        ) => Promise<unknown>;
        removeLabel: (
          params: Repo & {issue_number: number; name: string}
        ) => Promise<unknown>;
      };
    };
  };
  label: string;
  // false when the build job skipped the schemas because the PR touches no API paths
  schemasBuilt: boolean;
  // the merge-base's openapi-derefed.json and rpc_method_schema.json, from openapi-diff.sh baseline
  baselineDir: string;
  prSpecPath: string;
  prRpcSchemaPath: string;
}

function schemasChanged({
  schemasBuilt,
  baselineDir,
  prSpecPath,
  prRpcSchemaPath,
}: Pick<SyncArgs, 'schemasBuilt' | 'baselineDir' | 'prSpecPath' | 'prRpcSchemaPath'>) {
  if (!schemasBuilt) {
    return false;
  }
  const differs = (name: string, prPath: string) =>
    !readFileSync(join(baselineDir, name)).equals(readFileSync(prPath));
  return (
    differs('openapi-derefed.json', prSpecPath) ||
    differs('rpc_method_schema.json', prRpcSchemaPath)
  );
}

export async function syncApiChangelogLabel({
  github,
  context,
  core,
  label,
  ...schemas
}: SyncArgs): Promise<void> {
  const pr = context.payload.pull_request;
  const params = {...context.repo, issue_number: pr.number};
  const changed = schemasChanged(schemas);
  const labelled = pr.labels.some(({name}) => name === label);

  if (changed && !labelled) {
    // creates the label in the repository if it doesn't exist yet
    await github.rest.issues.addLabels({...params, labels: [label]});
    core.info(`Added "${label}": this PR changes what @sentry/api ships.`);
  } else if (!changed && labelled) {
    try {
      await github.rest.issues.removeLabel({...params, name: label});
    } catch (error) {
      // someone removed it after this run's event
      if ((error as {status?: number}).status !== 404) {
        throw error;
      }
    }
    core.info(`Removed "${label}": this PR no longer changes what @sentry/api ships.`);
  } else {
    core.info(`"${label}" is already ${changed ? 'set' : 'unset'}.`);
  }
}
