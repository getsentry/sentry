import {IconChevron} from '@sentry/icons/chevron';

/** Shared by the select's trigger and the placeholder shown while it loads. */
export const BREADCRUMB_SELECT_TRIGGER_PROPS = {
  size: 'zero',
  variant: 'transparent',
  icon: <IconChevron size="xs" direction="down" />,
} as const;
