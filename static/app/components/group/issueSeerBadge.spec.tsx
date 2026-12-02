import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {IssueSeerBadge} from './issueSeerBadge';

describe('IssueSeerBadge', () => {
  // The badge only renders once Seer has something to show, which
  // `getAutofixRunExists` reads off the seer autofix summary.
  const group = GroupFixture({
    id: '101',
    seerAutofixLastTriggered: '2026-07-20T12:00:00Z',
  });

  it('links to the autofix tab', () => {
    render(<IssueSeerBadge group={group} />, {organization: OrganizationFixture()});

    expect(screen.getByRole('link')).toHaveAttribute(
      'href',
      '/organizations/org-slug/issues/101/autofix/'
    );
  });
});
