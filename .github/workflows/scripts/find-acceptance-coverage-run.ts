/**
 * Finds the run that uploaded the newest acceptance coverage on master, for
 * acceptance.yml's select-tests job to download.
 *
 * Invoked from `.github/workflows/acceptance.yml` via actions/github-script.
 * Sets the `run-id` output, or leaves it empty when no run on master has
 * unexpired coverage, so select-tests runs the whole suite for Python changes.
 *
 * `.github/workflows/jest-balance.yml` also uses it to find the previous
 * jest-balance.json.
 */

const BASE_BRANCH = 'master';

export interface Artifact {
  created_at: string | null;
  expired: boolean;
  workflow_run?: {
    head_branch?: string | null;
    head_repository_id?: number;
    id?: number;
    repository_id?: number;
  } | null;
}

interface Repo {
  owner: string;
  repo: string;
}

/**
 * The subset of the actions/github-script arguments we depend on. Typed locally
 * because @actions/github is not a repo dependency.
 */
export interface FindArgs {
  artifactName: string;
  context: {repo: Repo};
  core: {
    info: (message: string) => void;
    setOutput: (name: string, value: string) => void;
  };
  github: {
    rest: {
      actions: {
        listArtifactsForRepo: (
          params: Repo & {name: string; per_page: number}
        ) => Promise<{data: {artifacts: Artifact[]}}>;
      };
    };
  };
}

/**
 * The run of the newest unexpired artifact uploaded by a run on master of this
 * repository. Fork pull request runs can upload an artifact with the same name
 * from a fork branch that is also called master, so the head repository must
 * be this repository.
 */
export function newestMasterRunId(artifacts: Artifact[]): number | null {
  const candidates = artifacts.filter(
    a =>
      !a.expired &&
      a.workflow_run?.id !== undefined &&
      a.workflow_run.head_branch === BASE_BRANCH &&
      a.workflow_run.head_repository_id === a.workflow_run.repository_id
  );
  candidates.sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''));
  return candidates[0]?.workflow_run?.id ?? null;
}

export async function findAcceptanceCoverageRun({
  artifactName,
  context,
  core,
  github,
}: FindArgs): Promise<void> {
  if (!artifactName) {
    throw new Error('artifactName is required');
  }
  const {data} = await github.rest.actions.listArtifactsForRepo({
    ...context.repo,
    name: artifactName,
    per_page: 100,
  });
  const runId = newestMasterRunId(data.artifacts);
  if (runId === null) {
    core.info(`No unexpired ${artifactName} artifact from ${BASE_BRANCH}`);
    return;
  }
  core.info(`Using ${artifactName} from run ${runId}`);
  core.setOutput('run-id', String(runId));
}
