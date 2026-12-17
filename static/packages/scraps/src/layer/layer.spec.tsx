import {render, screen} from '@testing-library/react';

import {Layer} from './index';

describe('Layer', () => {
  it('isolates a div by default', () => {
    render(<Layer data-test-id="layer">Content</Layer>);

    const layer = screen.getByTestId('layer');
    expect(layer.tagName).toBe('DIV');
    expect(layer).toHaveStyle({isolation: 'isolate'});
    expect(layer).not.toHaveStyle({zIndex: '1'});
  });

  it('renders the element passed to as', () => {
    render(<Layer as="main">Content</Layer>);

    expect(screen.getByRole('main')).toHaveStyle({isolation: 'isolate'});
  });

  it.each([
    ['low', '1'],
    ['medium', '2'],
    ['high', '3'],
  ] as const)(
    'orders a raised %s elevation above lower siblings',
    (elevation, zIndex) => {
      render(
        <Layer placement="raised" elevation={elevation} data-test-id="layer">
          Content
        </Layer>
      );

      expect(screen.getByTestId('layer')).toHaveStyle({isolation: 'isolate', zIndex});
    }
  );

  it('raises a Layer without an elevation to the lowest one', () => {
    render(
      <Layer placement="raised" data-test-id="layer">
        Content
      </Layer>
    );

    expect(screen.getByTestId('layer')).toHaveStyle({zIndex: '1'});
  });

  it('orders a raised Layer by its own elevation, not an inherited one', () => {
    render(
      <Layer elevation="high">
        <Layer placement="raised" data-test-id="layer">
          Content
        </Layer>
      </Layer>
    );

    expect(screen.getByTestId('layer')).toHaveStyle({zIndex: '1'});
  });

  it('keeps a Layer with only an elevation in DOM order', () => {
    render(
      <Layer elevation="high" data-test-id="layer">
        Content
      </Layer>
    );

    expect(screen.getByTestId('layer')).not.toHaveStyle({zIndex: '3'});
  });

  it('places a Layer behind the rest of its parent', () => {
    render(
      <Layer placement="behind" elevation="high" data-test-id="layer">
        Content
      </Layer>
    );

    expect(screen.getByTestId('layer')).toHaveStyle({zIndex: '-1'});
  });

  it('applies to a rendered element without a wrapper', () => {
    render(
      <Layer placement="raised">{props => <header {...props}>Header</header>}</Layer>
    );

    expect(screen.getByRole('banner')).toHaveStyle({isolation: 'isolate', zIndex: '1'});
  });

  it('forwards refs', () => {
    const ref = {current: null as HTMLElement | null};
    render(<Layer ref={ref}>Content</Layer>);

    expect(ref.current).toBe(screen.getByText('Content'));
  });
});
