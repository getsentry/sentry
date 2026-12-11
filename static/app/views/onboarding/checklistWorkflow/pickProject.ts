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
  {label: 'first error', test: (p: Project) => p.firstEvent !== null},
  {label: 'first span', test: (p: Project) => p.firstTransactionEvent},
  {label: 'first log', test: (p: Project) => p.hasLogs},
  {label: 'first metric', test: (p: Project) => p.hasTraceMetrics},
  {label: 'first replay', test: (p: Project) => p.hasReplays},
  {label: 'first profile', test: (p: Project) => p.hasProfiles},
] as const;

export function getProjectSignals(project: Project): string[] {
  const signals: string[] = DATA_SIGNALS.filter(signal => signal.test(project)).map(
    signal => signal.label
  );
  if (!isDefaultPlatform(project.platform)) {
    signals.push('has platform');
  }
  return signals;
}

function compareProjects(a: Project, b: Project) {
  for (const signal of DATA_SIGNALS) {
    const diff = Number(signal.test(b)) - Number(signal.test(a));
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
  if (projects.length === 0) {
    return {kind: 'create', ranked: []};
  }
  if (projects.length === 1) {
    return {kind: 'only', project: projects[0]!, ranked: projects};
  }
  const ranked = projects.toSorted(compareProjects);
  return {kind: 'ranked', project: ranked[0]!, ranked};
}
