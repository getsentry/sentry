import {autoUpdate, useFloating} from '@floating-ui/react-dom';
import {render, renderHook, screen} from '@testing-library/react';
import {userEvent} from '@testing-library/user-event';

import {useOverlay} from '@sentry/scraps/useOverlay';

jest.mock('@floating-ui/react-dom', () => ({
  ...jest.requireActual('@floating-ui/react-dom'),
  useFloating: jest.fn(),
}));

const mockUseFloating = jest.mocked(useFloating);

function OverlayNextToLink({onLinkClick}: {onLinkClick: () => void}) {
  const {isOpen, triggerProps, overlayProps} = useOverlay();
  return (
    <div>
      <button {...triggerProps}>Open</button>
      {isOpen && <div {...overlayProps}>Overlay</div>}
      <a
        href="/elsewhere/"
        onClick={event => {
          event.preventDefault();
          onLinkClick();
        }}
      >
        Elsewhere
      </a>
    </div>
  );
}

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

  it('lets a click on a link outside the overlay reach its handler', async () => {
    const onLinkClick = jest.fn();
    render(<OverlayNextToLink onLinkClick={onLinkClick} />);

    await userEvent.click(screen.getByRole('button', {name: 'Open'}));
    expect(screen.getByText('Overlay')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('link', {name: 'Elsewhere'}));
    expect(onLinkClick).toHaveBeenCalled();
    expect(screen.queryByText('Overlay')).not.toBeInTheDocument();
  });
});
