import {OrganizationFixture} from 'sentry-fixture/organization';

import type {CommandPaletteState} from 'sentry/components/commandPalette/ui/commandPaletteStateContext';
import {trackAnalytics} from 'sentry/utils/analytics';

import {toggleCommandPalette} from './modal';

jest.mock('sentry/utils/analytics');
jest.mock('sentry/components/commandPalette/ui/commandPalette', () => ({
  CommandPalette: () => null,
  modalCss: undefined,
}));

const closedState: CommandPaletteState = {
  action: null,
  input: {current: null},
  list: 'active',
  open: false,
  pendingReset: false,
  query: '',
  resetOnOpen: false,
};

describe('toggleCommandPalette', () => {
  it('tracks command_palette.opened when opening the palette', async () => {
    const organization = OrganizationFixture();
    const dispatch = jest.fn();

    await toggleCommandPalette({}, organization, closedState, dispatch, 'keyboard');

    expect(trackAnalytics).toHaveBeenCalledWith('command_palette.opened', {
      organization,
      source: 'keyboard',
    });
    expect(dispatch).toHaveBeenCalledWith({type: 'toggle modal'});
  });

  it('does not track command_palette.opened when closing the palette', async () => {
    const dispatch = jest.fn();

    await toggleCommandPalette(
      {},
      OrganizationFixture(),
      {...closedState, open: true},
      dispatch,
      'button'
    );

    expect(trackAnalytics).not.toHaveBeenCalled();
    expect(dispatch).toHaveBeenCalledWith({type: 'toggle modal'});
  });
});
