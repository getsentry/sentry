import {autoUpdate, useFloating} from '@floating-ui/react-dom';
import {renderHook} from '@testing-library/react';

import {useOverlay} from '@sentry/scraps/useOverlay';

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
