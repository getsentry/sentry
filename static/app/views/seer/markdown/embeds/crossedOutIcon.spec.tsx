import {Fragment} from 'react';
import {IconIssues} from '@sentry/icons/issues';
import {IconPlay} from '@sentry/icons/play';
import {IconDefaultsProvider} from '@sentry/icons/useIconDefaults';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {CrossedOutIcon} from './crossedOutIcon';

describe('CrossedOutIcon', () => {
  it('cuts a 1.5px gap on each side of a 1.5px slash out of the icon', () => {
    // 12px icon in a 16 unit viewBox: 1.5px is 2 units.
    render(
      <div data-test-id="icon">
        <IconDefaultsProvider size="xs">
          <CrossedOutIcon icon={IconIssues} />
        </IconDefaultsProvider>
      </div>
    );
    const icon = screen.getByTestId('icon');

    const slash = icon.querySelector('[data-test-id="cross-out"]')!;
    expect(slash).toHaveAttribute('height', '2');
    expect(slash).toHaveAttribute('transform', 'rotate(45 8 8)');

    const mask = icon.querySelector('mask')!;
    expect(mask.querySelector('rect[fill="black"]')).toHaveAttribute('height', '6');
    // The icon itself is what the mask cuts.
    expect(
      icon.querySelector(`g[mask="url(#${mask.id})"] path`)?.getAttribute('d')
    ).toBeTruthy();
  });

  it('gives each icon its own mask', () => {
    render(
      <Fragment>
        <div data-test-id="first">
          <CrossedOutIcon icon={IconIssues} />
        </div>
        <div data-test-id="second">
          <CrossedOutIcon icon={IconPlay} />
        </div>
      </Fragment>
    );

    const firstId = screen.getByTestId('first').querySelector('mask')!.id;
    const secondId = screen.getByTestId('second').querySelector('mask')!.id;
    expect(firstId).not.toBe(secondId);
    expect(screen.getByTestId('second').querySelector('g')).toHaveAttribute(
      'mask',
      `url(#${secondId})`
    );
  });
});
