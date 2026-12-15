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
  ] as const)('orders a %s elevation above lower siblings', (elevation, zIndex) => {
    render(
      <Layer elevation={elevation} data-test-id="layer">
        Content
      </Layer>
    );

    expect(screen.getByTestId('layer')).toHaveStyle({isolation: 'isolate', zIndex});
  });

  it('applies to a rendered element without a wrapper', () => {
    render(<Layer elevation="low">{props => <header {...props}>Header</header>}</Layer>);

    expect(screen.getByRole('banner')).toHaveStyle({isolation: 'isolate', zIndex: '1'});
  });

  it('forwards refs', () => {
    const ref = {current: null as HTMLElement | null};
    render(<Layer ref={ref}>Content</Layer>);

    expect(ref.current).toBe(screen.getByText('Content'));
  });
});
