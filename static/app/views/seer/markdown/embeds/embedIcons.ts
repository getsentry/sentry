import type {ComponentType} from 'react';
import {IconIssues} from '@sentry/icons/issues';
import {IconPlay} from '@sentry/icons/play';
import {IconSiren} from '@sentry/icons/siren';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {IconTimer} from '@sentry/icons/timer';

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
