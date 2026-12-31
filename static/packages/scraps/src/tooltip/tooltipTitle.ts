import type * as React from 'react';

/** JSX opens a non-modal dialog. Use aria-label to name the dialog. */
export type TooltipTitleProps =
  | {title: string | number | bigint | boolean | null | undefined; 'aria-label'?: never}
  | {'aria-label': string; title: React.ReactNode};

export function getTooltipKind(title: React.ReactNode): 'none' | 'text' | 'rich' {
  if (
    title == null ||
    typeof title === 'boolean' ||
    title === '' ||
    Number.isNaN(title)
  ) {
    return 'none';
  }

  if (
    typeof title === 'string' ||
    typeof title === 'number' ||
    typeof title === 'bigint'
  ) {
    return 'text';
  }

  return 'rich';
}

// Keep the title and label paired when forwarding them without the trigger props.
export function splitTooltipTitle<Props extends TooltipTitleProps>(props: Props) {
  const {title, 'aria-label': label, ...rest} = props;
  const tooltipProps: TooltipTitleProps =
    label === undefined ? {title} : {title, 'aria-label': label};
  return {tooltipProps, rest};
}
