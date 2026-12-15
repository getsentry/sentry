import type {PlatformKey} from 'sentry/types/platform';
import type {Project} from 'sentry/types/project';

/**
 * The backend accepts only an empty platform, "other", or a platform with
 * getting-started docs when creating a project, so "other" stands in for an
 * unpicked platform.
 */
export const NEW_PROJECT_DEFAULTS = {
  name: 'my-project',
  platform: 'other',
} as const satisfies {name: string; platform: PlatformKey};

export function isDefaultPlatform(platform: Project['platform'] | null | undefined) {
  return !platform || platform === 'other';
}

/**
 * Signals that the project already received data, from strongest to weakest.
 * A project with an earlier signal beats one without it; ties fall through to
 * the next signal.
 */
const DATA_SIGNALS = [
  (p: Project) => p.firstEvent !== null,
  (p: Project) => p.firstTransactionEvent,
  (p: Project) => p.hasLogs,
  (p: Project) => p.hasTraceMetrics,
  (p: Project) => p.hasReplays,
  (p: Project) => p.hasProfiles,
] as const;

function compareProjects(a: Project, b: Project) {
  for (const hasSignal of DATA_SIGNALS) {
    const diff = Number(hasSignal(b)) - Number(hasSignal(a));
    if (diff !== 0) {
      return diff;
    }
  }
  const platformDiff =
    Number(!isDefaultPlatform(b.platform)) - Number(!isDefaultPlatform(a.platform));
  if (platformDiff !== 0) {
    return platformDiff;
  }
  return Date.parse(b.dateCreated) - Date.parse(a.dateCreated);
}

export type ProjectPick =
  | {kind: 'create'; ranked: Project[]}
  | {kind: 'only'; project: Project; ranked: Project[]}
  | {kind: 'ranked'; project: Project; ranked: Project[]};

export function pickOnboardingProject(projects: Project[]): ProjectPick {
  const ranked = projects.toSorted(compareProjects);
  const [first] = ranked;
  if (!first) {
    return {kind: 'create', ranked: []};
  }
  return {kind: ranked.length === 1 ? 'only' : 'ranked', project: first, ranked};
}
