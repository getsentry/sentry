import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {WebhookSubject} from './webhookSubjects';

describe('WebhookSubject', () => {
  const organization = OrganizationFixture();

  it('links detector subjects to the monitor details page', () => {
    render(
      <WebhookSubject
        isInternal
        organization={organization}
        subjectId="42"
        subjectType="detector"
      />
    );

    expect(screen.getByRole('link', {name: 'Monitor 42'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/monitors/42/`
    );
  });

  it('does not link legacy alert rule subjects', () => {
    render(
      <WebhookSubject
        isInternal
        organization={organization}
        subjectId="7"
        subjectType="alert_rule"
      />
    );

    expect(screen.getByText('Alert Rule 7')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });
});
