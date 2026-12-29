import {FeedbackIssueFixture} from 'sentry-fixture/feedbackIssue';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {GroupActivityType, GroupStatus} from 'sentry/types/group';

import {FeedbackItemUsername} from './feedbackItemUsername';
import {MessageTitle} from './messageTitle';

describe('FeedbackItemUsername', () => {
  let seerSetupMock: ReturnType<typeof mockSeerSetup>;

  const mockSeerSetup = () => {
    return MockApiClient.addMockResponse({
      url: '/organizations/org-slug/seer/setup-check/',
      body: {billing: {hasAutofixQuota: false, hasScannerQuota: false}},
    });
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    seerSetupMock = mockSeerSetup();
  });

  it('should fallback to "Anonymous User" when no name/contact_email exist', () => {
    const issue = FeedbackIssueFixture({metadata: {name: null, contact_email: null}});
    render(<FeedbackItemUsername feedbackIssue={issue} />);

    expect(screen.getByText('Anonymous User')).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('should show name if that is all that exists', () => {
    const issue = FeedbackIssueFixture({
      metadata: {name: 'Foo Bar', contact_email: null},
    });
    render(<FeedbackItemUsername feedbackIssue={issue} />);

    expect(screen.getByText('Foo Bar')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Copy reporter details'})).toBeVisible();
    expect(screen.queryByRole('button', {name: /Email/})).not.toBeInTheDocument();
  });

  it('should show contact_email if that is all that exists', () => {
    const issue = FeedbackIssueFixture({
      metadata: {name: null, contact_email: 'foo@bar.com'},
    });
    render(<FeedbackItemUsername feedbackIssue={issue} />);

    expect(screen.getByText('foo@bar.com')).toBeInTheDocument();

    const mailtoButton = screen.getByRole('button', {name: /Email/});
    expect(mailtoButton).toHaveAttribute('aria-label', 'Email foo@bar.com');
    expect(mailtoButton).toHaveAttribute(
      'href',
      expect.stringContaining('mailto:foo@bar.com')
    );
  });

  it('should show both name and contact_email if they are set', () => {
    const issue = FeedbackIssueFixture({
      metadata: {name: 'Foo Bar', contact_email: 'foo@bar.com'},
    });
    render(<FeedbackItemUsername feedbackIssue={issue} />);

    expect(screen.getByText('Foo Bar')).toBeInTheDocument();
    expect(screen.getByText('foo@bar.com')).toBeInTheDocument();

    const mailtoButton = screen.getByRole('button', {name: /Email/});
    expect(mailtoButton).toHaveAttribute('aria-label', 'Email Foo Bar <foo@bar.com>');
    expect(mailtoButton).toHaveAttribute(
      'href',
      expect.stringContaining('mailto:foo@bar.com')
    );
  });

  it('should not show duplicate name & contact_email if they are the same value', () => {
    const issue = FeedbackIssueFixture({
      metadata: {name: 'foo@bar.com', contact_email: 'foo@bar.com'},
    });
    render(<FeedbackItemUsername feedbackIssue={issue} />);

    expect(screen.getAllByText('foo@bar.com')).toHaveLength(1);

    const mailtoButton = screen.getByRole('button', {name: /Email/});
    expect(mailtoButton).toHaveAttribute('aria-label', 'Email foo@bar.com');
    expect(mailtoButton).toHaveAttribute(
      'href',
      expect.stringContaining('mailto:foo@bar.com')
    );
  });

  it('copies the reporter name and email from the keyboard', async () => {
    const user = userEvent.setup();
    const issue = FeedbackIssueFixture({
      metadata: {name: 'Foo Bar', contact_email: 'foo@bar.com'},
    });
    render(<FeedbackItemUsername feedbackIssue={issue} />);

    await user.tab();
    expect(screen.getByRole('button', {name: 'Copy reporter details'})).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(await navigator.clipboard.readText()).toBe('Foo Bar <foo@bar.com>');
  });

  it.each([GroupStatus.RESOLVED, GroupStatus.UNRESOLVED])(
    'shows the resolution time only for currently resolved reports (%s)',
    async status => {
      const issue = FeedbackIssueFixture({
        status,
        activity: [
          {
            id: '1',
            type: GroupActivityType.SET_RESOLVED,
            dateCreated: '2024-04-06T12:30:00Z',
            data: {},
          },
        ],
      });
      render(<MessageTitle feedbackItem={issue} eventData={undefined} />);
      await userEvent.tab();
      expect(await screen.findByText('Submitted')).toBeVisible();
      if (status === GroupStatus.RESOLVED) {
        expect(screen.getByText('Resolved')).toBeVisible();
      } else {
        expect(screen.queryByText('Resolved')).not.toBeInTheDocument();
      }
    }
  );

  describe('AI summary functionality', () => {
    beforeEach(() => {
      ConfigStore.set('isSelfHosted', false);
    });

    it('uses the available summary as the card title and email subject', async () => {
      const issue = FeedbackIssueFixture({
        metadata: {
          name: 'Foo Bar',
          contact_email: 'foo@bar.com',
          summary: 'Login issue with payment flow',
        },
      });

      render(<MessageTitle feedbackItem={issue} eventData={undefined} />);

      await waitFor(() => {
        expect(seerSetupMock).toHaveBeenCalled();
      });

      expect(
        screen.getByRole('heading', {name: 'Login issue with payment flow'})
      ).toBeVisible();

      const mailtoButton = screen.getByRole('button', {
        name: 'Email Foo Bar <foo@bar.com>',
      });
      expect(mailtoButton).toHaveAttribute(
        'href',
        expect.stringContaining('Login%20issue%20with%20payment%20flow')
      );
    });

    it.each([
      {
        description: 'AI features are disabled',
        isSelfHosted: true,
        summary: 'Login issue with payment flow',
      },
      {
        description: 'AI features enabled but summary is null',
        isSelfHosted: false,
        summary: null,
      },
    ])(
      'should not display summary or include it in email subject when $description',
      async ({isSelfHosted, summary}) => {
        ConfigStore.set('isSelfHosted', isSelfHosted);
        const issue = FeedbackIssueFixture({
          metadata: {name: 'Foo Bar', contact_email: 'foo@bar.com', summary},
        });

        render(<MessageTitle feedbackItem={issue} eventData={undefined} />);

        await waitFor(() => {
          expect(seerSetupMock).toHaveBeenCalled();
        });

        expect(screen.queryByRole('heading', {level: 2})).not.toBeInTheDocument();

        const mailtoButton = screen.getByRole('button', {
          name: 'Email Foo Bar <foo@bar.com>',
        });
        expect(mailtoButton).toHaveAttribute(
          'href',
          expect.not.stringContaining('Login%20issue%20with%20payment%20flow')
        );
      }
    );
  });
});
