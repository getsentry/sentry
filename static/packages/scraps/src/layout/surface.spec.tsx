import type * as React from 'react';
import {createRef, Fragment} from 'react';
import {ThemeProvider} from '@emotion/react';
import {render, screen} from '@testing-library/react';
import {expectTypeOf} from 'expect-type';

import {Surface} from '@sentry/scraps/layout';
import {lightTheme} from '@sentry/scraps/theme';

function ThemeWrapper({children}: {children: React.ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

describe('Surface', () => {
  it('renders children', () => {
    render(<Surface>Hello Surface</Surface>, {wrapper: ThemeWrapper});
    expect(screen.getByText('Hello Surface')).toBeInTheDocument();
  });

  it('passes attributes to the underlying element', () => {
    render(<Surface data-test-id="surface">Hello</Surface>, {wrapper: ThemeWrapper});
    expect(screen.getByTestId('surface')).toBeInTheDocument();
  });

  it('does not bleed props to the DOM', () => {
    render(
      <Surface variant="overlay" elevation="high" radius="xl">
        Hello
      </Surface>,
      {wrapper: ThemeWrapper}
    );
    expect(screen.getByText('Hello')).not.toHaveAttribute('variant');
    expect(screen.getByText('Hello')).not.toHaveAttribute('elevation');
    expect(screen.getByText('Hello')).not.toHaveAttribute('radius');
  });

  it('attaches ref to the underlying element', () => {
    const ref = createRef<HTMLDivElement>();
    render(<Surface ref={ref}>Hello</Surface>, {wrapper: ThemeWrapper});
    expect(ref.current).toBeInTheDocument();
    expect(ref.current?.tagName).toBe('DIV');
  });

  it('reuses class names for the same props', () => {
    render(
      <Fragment>
        <Surface variant="primary" radius="md">
          First
        </Surface>
        <Surface variant="primary" radius="md">
          Second
        </Surface>
      </Fragment>,
      {wrapper: ThemeWrapper}
    );

    const first = screen.getByText('First').className;
    const second = screen.getByText('Second').className;
    expect(first).toEqual(second);
  });

  it('applies different class names for different variants', () => {
    render(
      <Fragment>
        <Surface variant="primary">Primary</Surface>
        <Surface variant="secondary">Secondary</Surface>
        <Surface variant="overlay">Overlay</Surface>
      </Fragment>,
      {wrapper: ThemeWrapper}
    );

    const primary = screen.getByText('Primary').className;
    const secondary = screen.getByText('Secondary').className;
    const overlay = screen.getByText('Overlay').className;

    expect(primary).not.toEqual(secondary);
    expect(primary).not.toEqual(overlay);
    expect(secondary).not.toEqual(overlay);
  });

  it('forbids a full border color, which the surface variant owns', () => {
    // @ts-expect-error - borderColor is not a Surface prop
    expectTypeOf(<Surface variant="overlay" borderColor="danger.vibrant" />).toBeObject();
  });

  it('applies different class names for different elevations', () => {
    render(
      <Fragment>
        <Surface variant="overlay" elevation="low">
          Low
        </Surface>
        <Surface variant="overlay" elevation="medium">
          Medium
        </Surface>
        <Surface variant="overlay" elevation="high">
          High
        </Surface>
      </Fragment>,
      {wrapper: ThemeWrapper}
    );

    const low = screen.getByText('Low').className;
    const medium = screen.getByText('Medium').className;
    const high = screen.getByText('High').className;
    expect(low).not.toEqual(high);
    expect(medium).not.toEqual(high);
  });
});
