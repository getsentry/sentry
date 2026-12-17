import type * as React from 'react';

/** JSX opens a non-modal dialog. Use aria-label to name the dialog. */
export type TooltipTitleProps =
  | {title: string | number | boolean | null | undefined; 'aria-label'?: undefined}
  | {'aria-label': string; title: React.ReactNode};

export function hasTooltipTitle(title: React.ReactNode) {
  return title != null && typeof title !== 'boolean' && title !== '';
}

// Keep the title and label paired when forwarding them without the trigger props.
export function splitTooltipTitle<Props extends TooltipTitleProps>(props: Props) {
  const {title, 'aria-label': label, ...rest} = props;
  const tooltipProps: TooltipTitleProps =
    label === undefined ? {title} : {title, 'aria-label': label};
  return {tooltipProps, rest};
}
