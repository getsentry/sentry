import type * as React from 'react';
import {createRef, Fragment} from 'react';
import {ThemeProvider} from '@emotion/react';
import {render, screen} from '@testing-library/react';
import {expectTypeOf} from 'expect-type';

import {
  Container,
  type ContainerProps,
  type ContainerPropsWithRenderFunction,
} from '@sentry/scraps/layout';
import {lightTheme} from '@sentry/scraps/theme';

function ThemeWrapper({children}: {children: React.ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

describe('Container', () => {
  it('renders children', () => {
    render(<Container>Hello</Container>, {wrapper: ThemeWrapper});
    expect(screen.getByText('Hello')).toBeInTheDocument();
  });

  it('implements render prop', () => {
    render(
      <section>
        <Container borderColor="primary">{props => <p {...props}>Hello</p>}</Container>
      </section>,
      {wrapper: ThemeWrapper}
    );

    expect(screen.getByText('Hello')?.tagName).toBe('P');
    expect(screen.getByText('Hello').parentElement?.tagName).toBe('SECTION');

    expect(screen.getByText('Hello')).not.toHaveAttribute('border', 'primary');
  });

  it('keeps edgeGutter clear of the notch', () => {
    render(
      <Container padding="xs" edgeGutter="lg">
        Hello
      </Container>,
      {wrapper: ThemeWrapper}
    );

    const element = screen.getByText('Hello');
    const css = Array.from(document.styleSheets)
      .flatMap(sheet => Array.from(sheet.cssRules))
      .map(rule => rule.cssText)
      .filter(text => Array.from(element.classList).some(name => text.includes(name)))
      .join('');
    expect(css).toContain('padding-left: max(12px, var(--safe-area-left, 0px))');
    expect(css).toContain('padding-right: max(12px, var(--safe-area-right, 0px))');
    expect(element).not.toHaveAttribute('edgegutter');
  });

  it('does not forward border props to the DOM', () => {
    render(
      <Container
        borderColor="transparent.neutral.muted"
        borderTopColor="danger.vibrant"
        borderWidth="xl"
      >
        Hello
      </Container>,
      {wrapper: ThemeWrapper}
    );

    const element = screen.getByText('Hello');
    expect(element).not.toHaveAttribute('borderColor');
    expect(element).not.toHaveAttribute('borderTopColor');
    expect(element).not.toHaveAttribute('borderWidth');
  });

  it('render prop guards against invalid attributes', () => {
    render(
      // @ts-expect-error - aria-activedescendant should be set on the child element
      <Container borderColor="primary" aria-activedescendant="what">
        {/* @ts-expect-error - this should be a React.ElementType */}
        {props => <p {...props}>Hello</p>}
      </Container>,
      {wrapper: ThemeWrapper}
    );

    expect(screen.getByText('Hello')).not.toHaveAttribute('aria-activedescendant');
  });

  it('render prop type is correctly inferred', () => {
    // Incompatible className type - should be string
    function Child({className}: {className: 'invalid'}) {
      return <p className={className}>Hello</p>;
    }

    render(
      <Container borderColor="primary">
        {/* @ts-expect-error - className is incompatible */}
        {props => <Child {...props} />}
      </Container>,
      {wrapper: ThemeWrapper}
    );
  });

  it('as=label props are correctly inferred', () => {
    render(
      <Container as="label" htmlFor="test-id">
        Hello World
      </Container>,
      {wrapper: ThemeWrapper}
    );
    expectTypeOf<ContainerProps<'label'>>().toHaveProperty('htmlFor');
  });

  it('passes attributes to the underlying element', () => {
    render(<Container data-test-id="container">Hello</Container>, {
      wrapper: ThemeWrapper,
    });
    expect(screen.getByTestId('container')).toBeInTheDocument();
  });

  it('renders as a different element if specified', () => {
    render(<Container as="section">Hello</Container>, {wrapper: ThemeWrapper});
    expect(screen.getByText('Hello').tagName).toBe('SECTION');
  });

  it('does not bleed attributes to the underlying element', () => {
    render(<Container radius="sm">Hello</Container>, {wrapper: ThemeWrapper});
    expect(screen.getByText('Hello')).not.toHaveAttribute('radius');
  });

  it('allows settings native html attributes', () => {
    render(<Container style={{color: 'red'}}>Hello</Container>, {wrapper: ThemeWrapper});
    expect(screen.getByText('Hello')).toHaveStyle({color: 'rgb(255, 0, 0)'});
  });

  it('attaches ref to the underlying element', () => {
    const ref = createRef<HTMLOListElement>();
    render(
      <Container ref={ref} as="ol">
        Hello
      </Container>,
      {wrapper: ThemeWrapper}
    );
    expect(ref.current).toBeInTheDocument();
    expect(ref.current?.tagName).toBe('OL');
  });

  it('reuses class names for the same props', () => {
    render(
      <Fragment>
        <Container radius="sm" padding="md">
          Padding First
        </Container>
        <Container radius="sm" padding="md">
          PaddingBottom First
        </Container>
      </Fragment>,
      {wrapper: ThemeWrapper}
    );

    const paddingFirst = screen.getByText('Padding First').className;
    const paddingBottomFirst = screen.getByText('PaddingBottom First').className;
    expect(paddingFirst).toEqual(paddingBottomFirst);
  });

  describe('types', () => {
    it('default signature limits children to React.ReactNode', () => {
      const props: ContainerProps<any> = {};
      expectTypeOf(props.children).toEqualTypeOf<React.ReactNode | undefined>();
    });

    it('render prop signature limits children to (props: {className: string}) => React.ReactNode | undefined', () => {
      const props: ContainerPropsWithRenderFunction = {children: () => {}};
      expectTypeOf(props.children).toEqualTypeOf<
        (props: {className: string}) => React.ReactNode | undefined
      >();
    });

    it('allows wrapper callbacks but rejects DOM handlers with a render prop', () => {
      type WrapperProps = ContainerPropsWithRenderFunction & {onCustom: () => void};
      const props: WrapperProps = {children: () => null, onCustom: () => {}};
      const withClick = {...props, onClick: props.onCustom};

      expectTypeOf(props).toMatchTypeOf<React.ComponentProps<typeof Container>>();
      expectTypeOf(withClick).not.toMatchTypeOf<React.ComponentProps<typeof Container>>();
    });

    it('forbids declaring a query container with a render prop', () => {
      const withContainerType: ContainerPropsWithRenderFunction = {
        children: () => null,
        // @ts-expect-error - containerType is not allowed with a render prop
        containerType: 'inline-size',
      };

      expectTypeOf(withContainerType).toBeObject();
    });
  });
});
