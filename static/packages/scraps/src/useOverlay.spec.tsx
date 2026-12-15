import {
  autoUpdate,
  computePosition,
  offset,
  platform,
  useFloating,
} from '@floating-ui/react-dom';
import {renderHook} from '@testing-library/react';

import {maxSize, useOverlay} from '@sentry/scraps/useOverlay';

jest.mock('@floating-ui/react-dom', () => ({
  ...jest.requireActual('@floating-ui/react-dom'),
  useFloating: jest.fn(),
}));

const mockUseFloating = jest.mocked(useFloating);

describe('useOverlay', () => {
  beforeEach(() => {
    mockUseFloating.mockReturnValue({
      x: 0,
      y: 0,
      placement: 'top',
      strategy: 'absolute',
      middlewareData: {},
      isPositioned: false,
      update: jest.fn(),
      refs: {
        reference: {current: null},
        floating: {current: null},
        setReference: jest.fn(),
        setFloating: jest.fn(),
      },
      elements: {reference: null, floating: null},
      floatingStyles: {},
    });
  });

  it('follows the trigger once a controlled overlay opens', () => {
    const {rerender} = renderHook(({isOpen}) => useOverlay({isOpen}), {
      initialProps: {isOpen: false},
    });

    expect(mockUseFloating).toHaveBeenLastCalledWith(
      expect.objectContaining({open: false, whileElementsMounted: undefined})
    );

    rerender({isOpen: true});

    expect(mockUseFloating).toHaveBeenLastCalledWith(
      expect.objectContaining({open: true, whileElementsMounted: autoUpdate})
    );
  });
});

describe('maxSize', () => {
  it('leaves out the trigger and offset from the space on the flipped side when sizing the overlay', async () => {
    const fakePlatform = {
      ...platform,
      getElementRects: () => ({
        reference: {x: 0, y: 200, width: 100, height: 40},
        floating: {x: 0, y: 0, width: 100, height: 500},
      }),
      getClippingRect: () => ({x: 0, y: 0, width: 1000, height: 300}),
      getDimensions: () => ({width: 100, height: 500}),
    };

    const {middlewareData} = await computePosition(
      document.createElement('button'),
      document.createElement('div'),
      {placement: 'bottom', middleware: [offset(8), maxSize({})], platform: fakePlatform}
    );

    expect(middlewareData.maxSize).toEqual({width: 1000, height: 192});
  });
});
