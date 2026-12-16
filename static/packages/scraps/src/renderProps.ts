import type * as React from 'react';

// The caller owns the DOM node when children is a render function. Keep the
// attribute names here so JSX also rejects DOM props passed through spreads.
export type RenderProps<T extends HTMLElement> = {
  children: (props: {className: string}) => React.ReactNode | undefined;
  as?: never;
  key?: never;
  ref?: never;
} & Partial<Record<Exclude<keyof React.HTMLAttributes<T>, 'children'>, never>>;
