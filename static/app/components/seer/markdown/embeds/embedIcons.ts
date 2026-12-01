import type {ComponentType} from 'react';
import {IconBug} from '@sentry/icons/bug';
import {IconCode} from '@sentry/icons/code';
import {IconIssues} from '@sentry/icons/issues';
import {IconList} from '@sentry/icons/list';
import {IconPlay} from '@sentry/icons/play';
import {IconPullRequest} from '@sentry/icons/pullRequest';
import {IconSiren} from '@sentry/icons/siren';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {IconTimer} from '@sentry/icons/timer';

import type {AutofixExplorerStep} from 'sentry/components/events/autofix/useExplorerAutofix';

import type {SeerEmbedName} from './schemas';

/**
 * The icon each resource embed shows for its resource. Shared so that Seer UI
 * outside the embeds, such as the composer's selection tag, shows a resource
 * with the same icon.
 */
export const SEER_EMBED_ICONS = {
  alert: IconSiren,
  issue: IconIssues,
  monitor: IconTimer,
  replay: IconPlay,
} satisfies Partial<Record<SeerEmbedName, ComponentType<SVGIconProps>>>;

/** The icon the autofix embed shows for each step, shared the same way. */
export const SEER_AUTOFIX_STEP_ICONS: Record<
  AutofixExplorerStep,
  ComponentType<SVGIconProps>
> = {
  root_cause: IconBug,
  solution: IconList,
  code_changes: IconCode,
  pr_iteration: IconPullRequest,
};
