import type * as React from 'react';

// The caller owns the DOM node when children is a render function. Keep the
// attribute names here so JSX also rejects DOM props passed through spreads.
export type RenderProps = {
  children: (props: {className: string}) => React.ReactNode;
  as?: never;
  key?: never;
  ref?: never;
} & Partial<Record<Exclude<keyof React.HTMLAttributes<HTMLElement>, 'children'>, never>>;
