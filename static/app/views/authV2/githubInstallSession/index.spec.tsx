import Cookies from 'js-cookie';
import {GithubInstallSessionConfirmFixture} from 'sentry-fixture/githubInstallSession';
import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {ConfigStore} from 'sentry/stores/configStore';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {waitForAuthorization} from 'sentry/views/authV2/oauth/testUtils';

import type {InstallSessionResult} from './types';
import GithubInstallSession from '.';

const url = '/github-install-sessions/session-id/';
const initialRouterConfig = {
  location: {pathname: '/extensions/github/install-sessions/session-id/'},
  route: '/extensions/github/install-sessions/:sessionId/',
};
const accounts = {
  githubAccount: 'example-gh',
  organization: {name: 'Example Org', slug: 'org-slug'},
};
const result: InstallSessionResult = {
  ...accounts,
  stage: 'result',
  status: 'completed',
  detail: null,
  isConnected: true,
  githubLogin: null,
};

describe('GithubInstallSession', () => {
  const originalConfig = ConfigStore.getState();

  beforeEach(() => {
    ConfigStore.set('user', UserFixture({email: 'approver@example.com'}));
  });

  afterEach(() => {
    cleanup();
    Cookies.remove('sc');
    ConfigStore.loadInitialData(originalConfig);
  });

  it('shows what is being connected, for whom, and the code to compare', async () => {
    MockApiClient.addMockResponse({url, body: GithubInstallSessionConfirmFixture()});
    render(<GithubInstallSession />, {initialRouterConfig});

    expect(await screen.findByText('ABCD-EFGH')).toBeInTheDocument();
    expect(screen.getByRole('group', {name: 'GitHub account'})).toHaveTextContent(
      'example-gh'
    );
    expect(screen.getByRole('group', {name: 'Sentry organization'})).toHaveTextContent(
      'Example Orgorg-slug'
    );
    expect(
      screen.getByText(/Started with the account of Carl Creator \(creator@example.com\)/)
    ).toBeInTheDocument();
    expect(screen.getByText('approver@example.com')).toBeInTheDocument();
    expect(screen.queryByText(/is already connected to/)).not.toBeInTheDocument();
  });

  it('says when Seer started the request', async () => {
    MockApiClient.addMockResponse({
      url,
      body: GithubInstallSessionConfirmFixture({createdByAgent: true}),
    });
    render(<GithubInstallSession />, {initialRouterConfig});

    expect(
      await screen.findByText(/Started by Seer with the account of Carl Creator/)
    ).toBeInTheDocument();
  });

  it("says when the creator's email address isn't verified", async () => {
    MockApiClient.addMockResponse({
      url,
      body: GithubInstallSessionConfirmFixture({
        creator: {name: 'Carl Creator', email: null},
      }),
    });
    render(<GithubInstallSession />, {initialRouterConfig});

    expect(
      await screen.findByText(
        /account of Carl Creator, whose email address isn't verified\./
      )
    ).toBeInTheDocument();
  });

  it('warns about organizations that already use the GitHub account', async () => {
    MockApiClient.addMockResponse({
      url,
      body: GithubInstallSessionConfirmFixture({
        connectedOrganizations: [{name: 'My Company', slug: 'my-company'}],
      }),
    });
    render(<GithubInstallSession />, {initialRouterConfig});

    expect(await screen.findByText('My Company (my-company)')).toBeInTheDocument();
    expect(
      screen.getByText(
        textWithMarkupMatcher(
          'This adds it to a different organization, Example Org (org-slug). Only continue if you meant to connect it there too.'
        )
      )
    ).toBeInTheDocument();
  });

  it('submits decisions as a page load, and delays only approval', async () => {
    Cookies.set('sc', 'csrf-token');
    MockApiClient.addMockResponse({url, body: GithubInstallSessionConfirmFixture()});
    render(<GithubInstallSession />, {initialRouterConfig});

    const approve = await screen.findByRole('button', {name: 'Continue to GitHub'});
    const cancel = screen.getByRole('button', {name: 'Cancel'});
    expect(approve).toBeDisabled();
    expect(cancel).toBeEnabled();

    await waitForAuthorization('Continue to GitHub');
    expect(approve).toBeEnabled();

    const form = approve.closest('form')!;
    expect(form).toHaveAttribute('method', 'POST');
    expect(form).toHaveAttribute(
      'action',
      '/extensions/github/install-sessions/session-id/confirm/'
    );
    expect(new FormData(form).get('csrfmiddlewaretoken')).toBe('csrf-token');
    expect(new FormData(form, approve).get('decision')).toBe('approve');
    expect(new FormData(form, cancel).get('decision')).toBe('deny');
  });

  it('submits once, until the browser comes back to the page', async () => {
    MockApiClient.addMockResponse({url, body: GithubInstallSessionConfirmFixture()});
    render(<GithubInstallSession />, {initialRouterConfig});
    const cancel = await screen.findByRole('button', {name: 'Cancel'});
    // Runs after the page's own handler, and stops jsdom from trying to navigate.
    const onSubmit = jest.fn((event: Event) => event.preventDefault());
    window.addEventListener('submit', onSubmit);

    try {
      await userEvent.click(cancel);
      await userEvent.click(cancel);
      expect(onSubmit).toHaveBeenCalledTimes(1);

      act(() => {
        window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}));
      });
      await userEvent.click(cancel);
      expect(onSubmit).toHaveBeenCalledTimes(2);
    } finally {
      window.removeEventListener('submit', onSubmit);
    }
  });

  it.each([
    {clicked: 'Continue to GitHub', other: 'Cancel', decision: 'approve'},
    {clicked: 'Cancel', other: 'Continue to GitHub', decision: 'deny'},
  ])(
    'shows that $clicked was clicked, until the browser comes back to the page',
    async ({clicked, other, decision}) => {
      MockApiClient.addMockResponse({url, body: GithubInstallSessionConfirmFixture()});
      render(<GithubInstallSession />, {initialRouterConfig});
      await waitForAuthorization('Continue to GitHub');
      const clickedButton = screen.getByRole('button', {name: clicked});
      const otherButton = screen.getByRole('button', {name: other});
      const onSubmit = (event: Event) => event.preventDefault();
      window.addEventListener('submit', onSubmit);

      try {
        await userEvent.click(clickedButton);
      } finally {
        window.removeEventListener('submit', onSubmit);
      }

      expect(clickedButton).toHaveAttribute('aria-busy', 'true');
      expect(otherButton).toBeDisabled();
      // A disabled button would leave its decision out of the form.
      expect(clickedButton).toBeEnabled();
      expect(
        new FormData(clickedButton.closest('form')!, clickedButton).get('decision')
      ).toBe(decision);

      act(() => {
        window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}));
      });
      expect(clickedButton).not.toHaveAttribute('aria-busy', 'true');
      expect(otherButton).toBeEnabled();
    }
  );

  it('goes where the server says to sign in', async () => {
    ConfigStore.set('user', null as any);
    MockApiClient.addMockResponse({
      url,
      body: {stage: 'redirect', redirectUrl: 'https://sentry.io/auth/login/'},
    });
    render(<GithubInstallSession />, {initialRouterConfig});

    await waitFor(() =>
      expect(testableWindowLocation.replace).toHaveBeenCalledWith(
        'https://sentry.io/auth/login/'
      )
    );
  });

  it('lets someone without permission switch accounts', async () => {
    MockApiClient.addMockResponse({
      url,
      statusCode: 403,
      body: {detail: "Your account doesn't have permission."},
    });
    render(<GithubInstallSession />, {initialRouterConfig});
    expect(
      await screen.findByText("Your account doesn't have permission.")
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Try again'})).not.toBeInTheDocument();

    const signOut = MockApiClient.addMockResponse({
      url: '/auth/',
      method: 'DELETE',
      body: {},
    });
    MockApiClient.addMockResponse({url: '/auth-v2/csrf/', body: {}});
    MockApiClient.addMockResponse({
      url,
      body: {stage: 'redirect', redirectUrl: 'https://sentry.io/auth/login/'},
    });
    await userEvent.click(screen.getByRole('button', {name: 'Switch account'}));

    await waitFor(() => expect(testableWindowLocation.replace).toHaveBeenCalled());
    expect(signOut).toHaveBeenCalled();
  });

  it('explains a request that does not exist', async () => {
    MockApiClient.addMockResponse({
      url,
      statusCode: 404,
      body: {detail: "This link isn't valid."},
    });
    render(<GithubInstallSession />, {initialRouterConfig});

    expect(await screen.findByText("This link isn't valid.")).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('retries after a server error', async () => {
    MockApiClient.addMockResponse({url, statusCode: 500, body: {}});
    render(<GithubInstallSession />, {initialRouterConfig});
    const retry = await screen.findByRole('button', {name: 'Try again'});

    MockApiClient.addMockResponse({url, body: GithubInstallSessionConfirmFixture()});
    await userEvent.click(retry);

    expect(await screen.findByText('ABCD-EFGH')).toBeInTheDocument();
  });

  it('offers the way back to GitHub', async () => {
    MockApiClient.addMockResponse({url, body: {...accounts, stage: 'github'}});
    render(<GithubInstallSession />, {initialRouterConfig});

    expect(
      await screen.findByRole('heading', {name: 'Finish on GitHub'})
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Continue to GitHub'})).toBeInTheDocument();
  });

  it('offers no decision on a request approved elsewhere', async () => {
    MockApiClient.addMockResponse({url, body: {...accounts, stage: 'elsewhere'}});
    render(<GithubInstallSession />, {initialRouterConfig});

    expect(
      await screen.findByText(/approved by someone else or in another browser/)
    ).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  describe('while connecting', () => {
    beforeEach(() => {
      jest.useFakeTimers({doNotFake: ['Date']});
    });

    afterEach(() => {
      try {
        cleanup();
        act(() => jest.runOnlyPendingTimers());
      } finally {
        jest.useRealTimers();
      }
    });

    it('updates by itself once GitHub is connected', async () => {
      MockApiClient.addMockResponse({url, body: {...accounts, stage: 'linking'}});
      render(<GithubInstallSession />, {initialRouterConfig});
      expect(await screen.findByText('This takes a few seconds.')).toBeInTheDocument();

      MockApiClient.addMockResponse({url, body: result});
      act(() => jest.advanceTimersByTime(3000));

      expect(
        await screen.findByRole('heading', {name: 'GitHub Is Connected'})
      ).toBeInTheDocument();
    });

    it('stops asking once the request is no longer available', async () => {
      MockApiClient.addMockResponse({url, body: {...accounts, stage: 'linking'}});
      render(<GithubInstallSession />, {initialRouterConfig});
      expect(await screen.findByText('This takes a few seconds.')).toBeInTheDocument();

      const request = MockApiClient.addMockResponse({
        url,
        statusCode: 404,
        body: {detail: "This link isn't valid."},
      });
      act(() => jest.advanceTimersByTime(3000));
      expect(await screen.findByText("This link isn't valid.")).toBeInTheDocument();

      act(() => jest.advanceTimersByTime(9000));
      expect(request).toHaveBeenCalledTimes(1);
    });

    it('keeps going after a server error', async () => {
      MockApiClient.addMockResponse({url, body: {...accounts, stage: 'github'}});
      render(<GithubInstallSession />, {initialRouterConfig});
      expect(
        await screen.findByRole('heading', {name: 'Finish on GitHub'})
      ).toBeInTheDocument();

      const failure = MockApiClient.addMockResponse({url, statusCode: 500, body: {}});
      act(() => jest.advanceTimersByTime(3000));
      await waitFor(() => expect(failure).toHaveBeenCalledTimes(1));
      expect(screen.getByRole('heading', {name: 'Finish on GitHub'})).toBeInTheDocument();

      MockApiClient.addMockResponse({url, body: result});
      act(() => jest.advanceTimersByTime(3000));
      expect(
        await screen.findByRole('heading', {name: 'GitHub Is Connected'})
      ).toBeInTheDocument();
    });
  });

  it.each([
    [{status: 'denied', isConnected: false}, 'Request Canceled'],
    [{status: 'expired', isConnected: false}, 'This Request Expired'],
    [{status: 'needs_owner_approval', isConnected: false}, 'Waiting for a GitHub Owner'],
    [{status: 'failed', isConnected: false}, "GitHub Wasn't Connected"],
    [{status: 'failed', isConnected: true}, "GitHub Setup Didn't Finish"],
  ] as const)('explains the result %j', async (overrides, title) => {
    MockApiClient.addMockResponse({
      url,
      body: {...result, ...overrides, detail: 'What happened.', githubLogin: 'octocat'},
    });
    render(<GithubInstallSession />, {initialRouterConfig});

    expect(await screen.findByRole('heading', {name: title})).toBeInTheDocument();
    expect(screen.getByText('What happened.')).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/You signed in to GitHub as octocat/))
    ).toBeInTheDocument();
  });
});
