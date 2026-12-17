import {render, renderHook, screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {useHotkeys} from '@sentry/scraps/hotkey';

describe('Sentry hotkey defaults', () => {
  it('fires modifier shortcuts in inputs and leaves single keys to the input', async () => {
    const modifierCallback = jest.fn();
    const keyCallback = jest.fn();
    renderHook(() =>
      useHotkeys([
        {hotkey: 'Control+K', callback: modifierCallback},
        {hotkey: 'K', callback: keyCallback},
      ])
    );
    render(<input aria-label="Editor" />);
    await userEvent.click(screen.getByRole('textbox', {name: 'Editor'}));

    await userEvent.keyboard('{Control>}k{/Control}');
    expect(modifierCallback).toHaveBeenCalledTimes(1);

    await userEvent.keyboard('k');
    expect(keyCallback).not.toHaveBeenCalled();
  });

  it('leaves Escape to inputs with ignoreInputs', async () => {
    const callback = jest.fn();
    const {rerender} = renderHook<void, {ignoreInputs?: boolean}>(
      options => useHotkeys([{hotkey: 'Escape', callback}], options),
      {initialProps: {ignoreInputs: true}}
    );
    render(<input aria-label="Editor" />);
    await userEvent.click(screen.getByRole('textbox', {name: 'Editor'}));

    await userEvent.keyboard('{Escape}');
    expect(callback).not.toHaveBeenCalled();

    rerender({});
    await userEvent.keyboard('{Escape}');
    expect(callback).toHaveBeenCalledTimes(1);
  });

  it('allows key events to reach other listeners', async () => {
    const callback = jest.fn();
    renderHook(() => useHotkeys([{hotkey: 'K', callback}]));
    const listener = jest.fn();
    window.addEventListener('keydown', listener);

    await userEvent.keyboard('k');
    window.removeEventListener('keydown', listener);

    expect(callback).toHaveBeenCalledTimes(1);
    expect(listener).toHaveBeenCalledTimes(1);
  });
});
