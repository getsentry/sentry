import {Fragment, useState} from 'react';
import {focusManager} from '@tanstack/react-query';
import {GitHubIntegrationFixture} from 'sentry-fixture/githubIntegration';
import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {GitLabIntegrationFixture} from 'sentry-fixture/gitlabIntegration';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  cleanup,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {Button} from '@sentry/scraps/button';
import {GlobalModal} from '@sentry/scraps/modal';
import {
  PictureInPictureProvider,
  usePictureInPicture,
} from '@sentry/scraps/pictureInPicture';

import * as pipelineModal from 'sentry/components/pipeline/modal';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {PendingUserInput} from 'sentry/views/seerExplorer/types';

import {ConnectScmBlock} from './connectScmBlock';

jest.mock('sentry/utils/analytics');

const REPO_ACCESS_URL = '/organizations/org-slug/seer/repo-access/';
const REPOS_LINK = '/settings/org-slug/repos/';
const INTEGRATION_REQUEST_URL = '/organizations/org-slug/integration-requests/';
const INTEGRATIONS_URL = '/organizations/org-slug/integrations/';

function expectPopupGone() {
  expect(screen.queryByText(/acme\/app/)).not.toBeInTheDocument();
}

describe('ConnectScmBlock', () => {
  const organization = OrganizationFixture({slug: 'org-slug'});
  // Can't install integrations.
  const memberOrganization = OrganizationFixture({
    slug: 'org-slug',
    access: ['org:read', 'project:read', 'team:read'],
  });

  beforeEach(() => {
    MockApiClient.addMockResponse({url: INTEGRATIONS_URL, body: []});
  });

  function mockRepoAccess(status: string, connectedAccounts: string[] = []) {
    return MockApiClient.addMockResponse({
      url: REPO_ACCESS_URL,
      body: {status, connectedAccounts},
      match: [MockApiClient.matchQuery({repoName: 'acme/app'})],
    });
  }

  /** Answers the check without a repo: whether source control is connected. */
  function mockSourceControl(status: string) {
    return MockApiClient.addMockResponse({
      url: REPO_ACCESS_URL,
      body: {status, connectedAccounts: []},
      match: [
        (_url: string, options: {query?: Record<string, unknown>}) =>
          options.query?.repoName === undefined,
      ],
    });
  }

  function renderBlock({
    failureReason = 'no_scm_integration',
    org = organization,
    repoName = 'acme/app',
  }: {
    failureReason?: string;
    org?: typeof organization;
    /** Null for a list of repos that came back empty. */
    repoName?: string | null;
  } = {}) {
    const respondToUserInput = jest.fn();
    const pendingInput: PendingUserInput = {
      id: 'input-id',
      input_type: 'connect_scm',
      data: {repo_name: repoName, failure_reason: failureReason},
    };
    render(
      <ConnectScmBlock
        pendingInput={pendingInput}
        respondToUserInput={respondToUserInput}
      />,
      {organization: org, additionalWrapper: PictureInPictureProvider}
    );
    return respondToUserInput;
  }

  it('shows that it is checking until the first answer', async () => {
    mockRepoAccess('repo_not_in_sentry');
    renderBlock({failureReason: 'repo_not_in_sentry'});

    expect(
      screen.getByText('Checking whether Seer can access acme/app')
    ).toBeInTheDocument();
    expect(
      screen.queryByText(
        'You can also tell Seer to use a different repo or continue without code.'
      )
    ).not.toBeInTheDocument();

    expect(await screen.findByText("Seer can't access acme/app")).toBeInTheDocument();
    expect(
      screen.queryByText('Checking whether Seer can access acme/app')
    ).not.toBeInTheDocument();
  });

  describe('connecting source control', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/config/integrations/',
        body: {
          providers: [
            GitHubIntegrationProviderFixture(),
            GitHubIntegrationProviderFixture({
              key: 'bitbucket',
              slug: 'bitbucket',
              name: 'Bitbucket',
            }),
          ],
        },
      });
    });

    it('opens a modal to connect it when nothing is connected', async () => {
      mockRepoAccess('no_scm_integration');
      renderBlock();
      renderGlobalModal({organization});

      expect(await screen.findByText("Seer can't access acme/app")).toBeInTheDocument();
      expect(
        screen.getByText('No source control is connected to this organization.')
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Connect source control'}));

      const modal = await screen.findByRole('dialog');
      expect(modal).toHaveTextContent(
        'Seer needs access to acme/app. Connect the source control account it belongs to.'
      );
      expect(await screen.findByRole('button', {name: 'Add GitHub'})).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Add Bitbucket'})
      ).not.toBeInTheDocument();
      expect(trackAnalytics).toHaveBeenCalledWith(
        'seer.explorer.connect_scm_modal.opened',
        expect.objectContaining({source: 'chat', has_repo: true, input_id: 'input-id'})
      );
    });

    it('lists the connected accounts when the repo is under another one', async () => {
      mockRepoAccess('scm_account_not_connected', ['acme-labs', 'my-group']);
      renderBlock({failureReason: 'scm_account_not_connected'});

      expect(
        await screen.findByText(
          "This repo's account isn't connected to this organization. Connected: acme-labs, my-group."
        )
      ).toBeInTheDocument();
    });

    it('continues the chat and closes the modal once Seer can access the repo', async () => {
      jest
        .spyOn(pipelineModal, 'PipelineModal')
        .mockImplementation(({onComplete, closeModal}) => (
          <Button
            onClick={() => {
              onComplete?.(GitHubIntegrationFixture() as never);
              closeModal();
            }}
          >
            Finish install
          </Button>
        ));
      mockRepoAccess('no_scm_integration');
      const respondToUserInput = jest.fn();
      render(
        <Fragment>
          <ConnectScmBlock
            pendingInput={{
              id: 'input-id',
              input_type: 'connect_scm',
              data: {repo_name: 'acme/app', failure_reason: 'no_scm_integration'},
            }}
            respondToUserInput={respondToUserInput}
          />
          <GlobalModal />
        </Fragment>,
        {organization, additionalWrapper: PictureInPictureProvider}
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Connect source control'})
      );
      await userEvent.click(await screen.findByRole('button', {name: 'Add GitHub'}));
      MockApiClient.addMockResponse({
        url: REPO_ACCESS_URL,
        body: {status: 'found', connectedAccounts: []},
        match: [MockApiClient.matchQuery({integrationId: GitHubIntegrationFixture().id})],
      });
      await userEvent.click(screen.getByRole('button', {name: 'Finish install'}));

      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
      expect(respondToUserInput).toHaveBeenCalledTimes(1);
    });
  });

  describe('while the chat is popped out', () => {
    afterEach(() => {
      // @ts-expect-error - cleaning up the PiP stub
      delete window.documentPictureInPicture;
    });

    it('asks to move the chat back to the main window', async () => {
      const pipWindow = Object.assign(new EventTarget(), {
        document: document.implementation.createHTMLDocument('pip'),
        closed: false,
        focus: jest.fn(),
        close: jest.fn(),
      });
      Object.defineProperty(window, 'documentPictureInPicture', {
        configurable: true,
        writable: true,
        value: {window: null, requestWindow: jest.fn().mockResolvedValue(pipWindow)},
      });
      function Chat() {
        const {requestPipWindow} = usePictureInPicture();
        return (
          <Fragment>
            <Button onClick={() => requestPipWindow()}>Pop out</Button>
            <ConnectScmBlock
              pendingInput={{
                id: 'input-id',
                input_type: 'connect_scm',
                data: {repo_name: 'acme/app', failure_reason: 'no_scm_integration'},
              }}
              respondToUserInput={jest.fn()}
            />
          </Fragment>
        );
      }
      mockRepoAccess('no_scm_integration');
      render(<Chat />, {organization, additionalWrapper: PictureInPictureProvider});

      await userEvent.click(screen.getByRole('button', {name: 'Pop out'}));

      expect(
        await screen.findByText('To fix this, move the chat back into the main window.')
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Connect source control'})
      ).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Move chat back'}));
      expect(pipWindow.close).toHaveBeenCalled();
    });
  });

  it('links to repositories when the repo is not in Sentry', async () => {
    mockRepoAccess('repo_not_in_sentry');
    renderBlock({failureReason: 'repo_not_in_sentry'});

    expect(
      await screen.findByText(
        "This repo isn't in Sentry. Check its name, and that Sentry has access to it."
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Go to repositories'})).toHaveAttribute(
      'href',
      REPOS_LINK
    );
  });

  it("links to the GitHub app's repo access when the repo is not in Sentry", async () => {
    mockRepoAccess('repo_not_in_sentry');
    MockApiClient.addMockResponse({
      url: INTEGRATIONS_URL,
      body: [
        GitHubIntegrationFixture({
          id: '2',
          domainName: 'github.com/other-org',
          externalId: '999',
          accountType: 'Organization',
        }),
        GitHubIntegrationFixture({
          domainName: 'github.com/acme',
          externalId: '123',
          accountType: 'Organization',
        }),
      ],
    });
    renderBlock({failureReason: 'repo_not_in_sentry'});

    expect(
      await screen.findByText(
        "This repo isn't in Sentry. Check its name. If it's right, give Sentry access to it with Manage repositories."
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Manage repositories'})).toHaveAttribute(
      'href',
      'https://github.com/organizations/acme/settings/installations/123'
    );
  });

  it('skips another provider with the same account name for Manage repositories', async () => {
    mockRepoAccess('repo_not_in_sentry');
    MockApiClient.addMockResponse({
      url: INTEGRATIONS_URL,
      body: [
        GitLabIntegrationFixture({
          id: '2',
          domainName: 'gitlab.com/acme',
          externalId: '999',
        }),
        GitHubIntegrationFixture({
          domainName: 'github.com/acme',
          externalId: '123',
          accountType: 'Organization',
        }),
      ],
    });
    renderBlock({failureReason: 'repo_not_in_sentry'});

    expect(
      await screen.findByRole('button', {name: 'Manage repositories'})
    ).toHaveAttribute(
      'href',
      'https://github.com/organizations/acme/settings/installations/123'
    );
  });

  it('shows that it is checking until it knows where Manage repositories goes', async () => {
    mockRepoAccess('repo_not_in_sentry');
    const integrationsResponse = Promise.withResolvers<void>();
    const integrations = MockApiClient.addMockResponse({
      url: INTEGRATIONS_URL,
      body: [
        GitHubIntegrationFixture({
          domainName: 'github.com/acme',
          externalId: '123',
          accountType: 'Organization',
        }),
      ],
      asyncDelay: integrationsResponse.promise,
    });
    renderBlock({failureReason: 'repo_not_in_sentry'});

    // The access check has answered, and the integrations haven't.
    await waitFor(() => expect(integrations).toHaveBeenCalled());
    expect(
      screen.getByText('Checking whether Seer can access acme/app')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Go to repositories'})
    ).not.toBeInTheDocument();

    integrationsResponse.resolve();
    expect(
      await screen.findByRole('button', {name: 'Manage repositories'})
    ).toBeInTheDocument();
  });

  it('links to repositories when it cannot look up the integrations', async () => {
    mockRepoAccess('repo_not_in_sentry');
    MockApiClient.addMockResponse({url: INTEGRATIONS_URL, statusCode: 500, body: {}});
    renderBlock({failureReason: 'repo_not_in_sentry'});

    expect(
      await screen.findByRole('button', {name: 'Go to repositories'})
    ).toHaveAttribute('href', REPOS_LINK);
  });

  it('lets a member request source control instead of connecting it', async () => {
    mockRepoAccess('scm_account_not_connected', ['acme-labs']);
    const request = MockApiClient.addMockResponse({
      url: INTEGRATION_REQUEST_URL,
      method: 'POST',
      statusCode: 201,
    });
    renderBlock({failureReason: 'scm_account_not_connected', org: memberOrganization});

    await userEvent.click(
      await screen.findByRole('button', {name: 'Request installation'})
    );

    expect(
      screen.queryByRole('button', {name: 'Connect source control'})
    ).not.toBeInTheDocument();
    expect(request).toHaveBeenCalledWith(
      INTEGRATION_REQUEST_URL,
      expect.objectContaining({
        data: {
          providerType: 'category',
          providerSlug: 'source code management',
          message:
            "Seer can't access acme/app. This repo's account isn't connected to this organization. Connected: acme-labs.",
          repoName: 'acme/app',
          seerInputId: 'input-id',
        },
      })
    );
    expect(
      await screen.findByRole('button', {name: 'Installation requested'})
    ).toBeDisabled();
  });

  it("keeps a member's request when the chat moves", async () => {
    function MovingChat() {
      const [place, setPlace] = useState('sidebar');
      return (
        <Fragment>
          <Button onClick={() => setPlace('popped out')}>Pop out</Button>
          <ConnectScmBlock
            key={place}
            pendingInput={{
              id: 'input-id',
              input_type: 'connect_scm',
              data: {repo_name: 'acme/app', failure_reason: 'no_scm_integration'},
            }}
            respondToUserInput={jest.fn()}
          />
        </Fragment>
      );
    }
    mockRepoAccess('no_scm_integration');
    const request = MockApiClient.addMockResponse({
      url: INTEGRATION_REQUEST_URL,
      method: 'POST',
      statusCode: 201,
    });
    render(<MovingChat />, {
      organization: memberOrganization,
      additionalWrapper: PictureInPictureProvider,
    });
    await userEvent.click(
      await screen.findByRole('button', {name: 'Request installation'})
    );
    expect(
      await screen.findByRole('button', {name: 'Installation requested'})
    ).toBeDisabled();

    await userEvent.click(screen.getByRole('button', {name: 'Pop out'}));

    expect(
      await screen.findByRole('button', {name: 'Installation requested'})
    ).toBeDisabled();
    expect(request).toHaveBeenCalledTimes(1);
  });

  it('lets a member request source control when none is connected', async () => {
    mockRepoAccess('no_scm_integration');
    renderBlock({org: memberOrganization});

    expect(
      await screen.findByRole('button', {name: 'Request installation'})
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'Request source control from your Sentry organization owners. You can also tell Seer to use a different repo or continue without code.'
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Connect source control'})
    ).not.toBeInTheDocument();
  });

  it('lets a member request access when the repo is not in Sentry', async () => {
    mockRepoAccess('repo_not_in_sentry');
    const integrations = MockApiClient.addMockResponse({
      url: INTEGRATIONS_URL,
      body: [GitHubIntegrationFixture({domainName: 'github.com/acme'})],
    });
    const request = MockApiClient.addMockResponse({
      url: INTEGRATION_REQUEST_URL,
      method: 'POST',
      statusCode: 201,
    });
    renderBlock({failureReason: 'repo_not_in_sentry', org: memberOrganization});

    await userEvent.click(await screen.findByRole('button', {name: 'Request access'}));

    expect(
      screen.getByText(
        'Request access from your Sentry organization owners. You can also tell Seer to use a different repo or continue without code.'
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Manage repositories'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Go to repositories'})
    ).not.toBeInTheDocument();
    expect(integrations).not.toHaveBeenCalled();
    expect(request).toHaveBeenCalledWith(
      INTEGRATION_REQUEST_URL,
      expect.objectContaining({
        data: {
          providerType: 'category',
          providerSlug: 'source code management',
          message:
            "Seer can't access acme/app. This repo isn't in Sentry. Check its name, and that Sentry has access to it.",
          repoName: 'acme/app',
          failureReason: 'repo_not_in_sentry',
          seerInputId: 'input-id',
        },
      })
    );
    expect(await screen.findByRole('button', {name: 'Access requested'})).toBeDisabled();
  });

  it('resumes the run when Seer can access the repo from the start', async () => {
    // The fix landed before the popup checked.
    mockRepoAccess('found');
    const respondToUserInput = renderBlock();

    await waitFor(expectPopupGone);
    expect(
      screen.queryByRole('button', {name: 'Connect source control'})
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Continue'})).not.toBeInTheDocument();
    expect(respondToUserInput).toHaveBeenCalledWith(
      'input-id',
      {decision: 'retry'},
      {onError: expect.any(Function)}
    );
    expect(respondToUserInput).toHaveBeenCalledTimes(1);
  });

  it('shows an error without a Continue button if resuming the run fails', async () => {
    mockRepoAccess('found');
    const respondToUserInput = renderBlock();

    await waitFor(() => expect(respondToUserInput).toHaveBeenCalledTimes(1));
    act(() => respondToUserInput.mock.lastCall?.[2].onError());

    expect(await screen.findByText("Seer couldn't resume the chat.")).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Continue'})).not.toBeInTheDocument();
    expect(respondToUserInput).toHaveBeenCalledTimes(1);
  });

  it('shows an error without repo setup actions for an ambiguous repo name', async () => {
    mockRepoAccess('repo_ambiguous');
    const respondToUserInput = renderBlock();

    expect(
      await screen.findByText("Seer couldn't open this repository.")
    ).toBeInTheDocument();
    expect(
      screen.queryByText(
        'You can also tell Seer to use a different repo or continue without code.'
      )
    ).not.toBeInTheDocument();
    expect(respondToUserInput).not.toHaveBeenCalled();
  });

  it('offers Continue when Sentry can not tell what is wrong', async () => {
    mockRepoAccess('unknown');
    renderBlock();

    expect(
      await screen.findByText(
        "Sentry can't tell what's wrong. Check the repo name, or continue and Seer will try again."
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Continue'})).toBeInTheDocument();
  });

  describe('while the fix is on its way', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      try {
        focusManager.setFocused(undefined);
        cleanup();
        // The popup's own timers update its state.
        act(() => jest.runOnlyPendingTimers());
      } finally {
        jest.useRealTimers();
      }
    });

    it('pauses while the tab is hidden, and checks once it comes back', async () => {
      mockRepoAccess('repo_not_in_sentry');
      const respondToUserInput = renderBlock({failureReason: 'repo_not_in_sentry'});
      expect(await screen.findByText("Seer can't access acme/app")).toBeInTheDocument();

      // The user is fixing it in another tab, and the repo reaches Sentry.
      act(() => focusManager.setFocused(false));
      MockApiClient.clearMockResponses();
      const check = mockRepoAccess('found');
      await act(() => jest.advanceTimersByTimeAsync(60_000));
      expect(check).not.toHaveBeenCalled();

      act(() => focusManager.setFocused(true));
      await waitFor(expectPopupGone);
      expect(check).toHaveBeenCalledTimes(1);
      expect(respondToUserInput).toHaveBeenCalledTimes(1);
    });

    it('checks again until Seer can access the repo, then resumes the run', async () => {
      mockRepoAccess('repo_not_in_sentry');
      const respondToUserInput = renderBlock({failureReason: 'repo_not_in_sentry'});
      expect(await screen.findByText("Seer can't access acme/app")).toBeInTheDocument();
      expect(respondToUserInput).not.toHaveBeenCalled();

      // The repo reaches Sentry.
      MockApiClient.clearMockResponses();
      const check = mockRepoAccess('found');
      await act(() => jest.advanceTimersByTimeAsync(5_000));

      await waitFor(expectPopupGone);
      expect(screen.queryByRole('button', {name: 'Continue'})).not.toBeInTheDocument();
      expect(respondToUserInput).toHaveBeenCalledTimes(1);
      await act(() => jest.advanceTimersByTimeAsync(30_000));
      expect(check).toHaveBeenCalledTimes(1);
      expect(respondToUserInput).toHaveBeenCalledTimes(1);
    });

    it('resumes once a failed import is fixed', async () => {
      MockApiClient.addMockResponse({
        url: REPO_ACCESS_URL,
        body: {status: 'unknown', connectedAccounts: [], syncFailure: 'failed'},
        match: [MockApiClient.matchQuery({repoName: 'acme/app'})],
      });
      const respondToUserInput = jest.fn();
      const pendingInput: PendingUserInput = {
        id: 'input-id',
        input_type: 'connect_scm',
        data: {repo_name: 'acme/app', failure_reason: 'repo_not_in_sentry'},
      };
      render(
        <ConnectScmBlock
          pendingInput={pendingInput}
          respondToUserInput={respondToUserInput}
        />,
        {organization, additionalWrapper: PictureInPictureProvider}
      );

      expect(
        await screen.findByText("Sentry couldn't finish importing repositories.")
      ).toBeInTheDocument();

      mockRepoAccess('found');
      await act(() => jest.advanceTimersByTimeAsync(5_000));

      await waitFor(expectPopupGone);
      expect(respondToUserInput).toHaveBeenCalledWith(
        'input-id',
        {decision: 'retry'},
        {onError: expect.any(Function)}
      );
    });

    it('keeps checking while checks fail before the first answer', async () => {
      const failed = MockApiClient.addMockResponse({
        url: REPO_ACCESS_URL,
        statusCode: 500,
      });
      renderBlock({failureReason: 'repo_not_in_sentry'});
      await act(() => jest.advanceTimersByTimeAsync(1_000));

      expect(failed).toHaveBeenCalledTimes(1);
      expect(
        screen.getByText("Couldn't check whether Seer can access acme/app")
      ).toBeInTheDocument();

      // The check works again.
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({url: INTEGRATIONS_URL, body: []});
      mockRepoAccess('repo_not_in_sentry');
      await act(() => jest.advanceTimersByTimeAsync(5_000));

      expect(await screen.findByText("Seer can't access acme/app")).toBeInTheDocument();
    });

    it('keeps the last answer up when a later check fails', async () => {
      mockRepoAccess('repo_not_in_sentry');
      renderBlock({failureReason: 'repo_not_in_sentry'});
      expect(await screen.findByText("Seer can't access acme/app")).toBeInTheDocument();

      MockApiClient.clearMockResponses();
      const failed = MockApiClient.addMockResponse({
        url: REPO_ACCESS_URL,
        statusCode: 500,
      });
      await act(() => jest.advanceTimersByTimeAsync(6_000));

      expect(failed).toHaveBeenCalled();
      expect(screen.getByText("Seer can't access acme/app")).toBeInTheDocument();
      expect(
        screen.getByText(
          'You can also tell Seer to use a different repo or continue without code.'
        )
      ).toBeInTheDocument();
    });

    it("stops checking when checking again can't help", async () => {
      const failed = MockApiClient.addMockResponse({
        url: REPO_ACCESS_URL,
        statusCode: 403,
      });
      renderBlock({failureReason: 'repo_not_in_sentry'});
      await act(() => jest.advanceTimersByTimeAsync(60_000));

      expect(failed).toHaveBeenCalledTimes(1);
      expect(
        screen.getByText("Couldn't check whether Seer can access acme/app")
      ).toBeInTheDocument();
    });

    it('keeps checking while Sentry gets the repos, then resumes the run', async () => {
      mockSourceControl('repos_syncing');
      const respondToUserInput = renderBlock({repoName: null});

      expect(
        await screen.findByText(
          "Source control is connected. Getting this organization's repos."
        )
      ).toBeInTheDocument();
      expect(
        screen.getByText('You can also tell Seer to continue without code.')
      ).toBeInTheDocument();
      expect(screen.queryByText("Seer couldn't open this repo.")).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Go to integrations'})
      ).not.toBeInTheDocument();

      // The repos reach Sentry.
      MockApiClient.clearMockResponses();
      mockSourceControl('found');
      await act(() => jest.advanceTimersByTimeAsync(5_000));

      await waitFor(() =>
        expect(respondToUserInput).toHaveBeenCalledWith(
          'input-id',
          {decision: 'retry'},
          {onError: expect.any(Function)}
        )
      );
      expect(screen.queryByText(/this organization's repos/)).not.toBeInTheDocument();
    });

    it("lets a member request again when what's wrong changes", async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockRepoAccess('no_scm_integration');
      const request = MockApiClient.addMockResponse({
        url: INTEGRATION_REQUEST_URL,
        method: 'POST',
        statusCode: 201,
      });
      renderBlock({org: memberOrganization});
      await user.click(await screen.findByRole('button', {name: 'Request installation'}));
      expect(
        await screen.findByRole('button', {name: 'Installation requested'})
      ).toBeDisabled();

      // An owner connected an account, but not the repo's.
      MockApiClient.clearMockResponses();
      mockRepoAccess('scm_account_not_connected', ['other-org']);
      MockApiClient.addMockResponse({
        url: INTEGRATION_REQUEST_URL,
        method: 'POST',
        statusCode: 201,
      });
      await act(() => jest.advanceTimersByTimeAsync(5_000));

      expect(
        await screen.findByText(
          "This repo's account isn't connected to this organization. Connected: other-org."
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Request installation'})).toBeEnabled();
      expect(request).toHaveBeenCalledTimes(1);
    });

    describe('when a check fails before an answer', () => {
      beforeEach(() => {
        MockApiClient.addMockResponse({url: REPO_ACCESS_URL, statusCode: 500});
      });

      it("says it couldn't check", async () => {
        renderBlock({failureReason: 'repo_not_in_sentry'});
        await act(() => jest.advanceTimersByTimeAsync(1_000));

        expect(
          screen.getByText("Couldn't check whether Seer can access acme/app")
        ).toBeInTheDocument();
        expect(
          screen.queryByText('Checking whether Seer can access acme/app')
        ).not.toBeInTheDocument();
        expect(
          screen.queryByRole('button', {name: 'Check again'})
        ).not.toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Continue'})).toBeInTheDocument();
        expect(
          screen.getByText(
            'You can also tell Seer to use a different repo or continue without code.'
          )
        ).toBeInTheDocument();
      });

      it('retries on Continue', async () => {
        const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
        const respondToUserInput = renderBlock({failureReason: 'repo_not_in_sentry'});
        await act(() => jest.advanceTimersByTimeAsync(1_000));

        await user.click(screen.getByRole('button', {name: 'Continue'}));

        expect(respondToUserInput).toHaveBeenCalledWith('input-id', {decision: 'retry'});
      });
    });
  });

  it('keeps the answer when the chat moves', async () => {
    function MovingChat() {
      const [place, setPlace] = useState('sidebar');
      return (
        <Fragment>
          <Button onClick={() => setPlace('popped out')}>Pop out</Button>
          <ConnectScmBlock
            key={place}
            pendingInput={{
              id: 'input-id',
              input_type: 'connect_scm',
              data: {repo_name: 'acme/app', failure_reason: 'repo_not_in_sentry'},
            }}
            respondToUserInput={jest.fn()}
          />
        </Fragment>
      );
    }
    mockRepoAccess('repo_not_in_sentry');
    render(<MovingChat />, {organization, additionalWrapper: PictureInPictureProvider});
    expect(await screen.findByText("Seer can't access acme/app")).toBeInTheDocument();

    // The check after the move doesn't come back.
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: REPO_ACCESS_URL,
      statusCode: 500,
      asyncDelay: new Promise<void>(() => {}),
    });
    await userEvent.click(screen.getByRole('button', {name: 'Pop out'}));

    expect(screen.getByText("Seer can't access acme/app")).toBeInTheDocument();
    expect(
      screen.queryByText('Checking whether Seer can access acme/app')
    ).not.toBeInTheDocument();
  });

  describe('after an earlier pause for the same repo', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      try {
        cleanup();
        // The popup's own timers update its state.
        act(() => jest.runOnlyPendingTimers());
      } finally {
        jest.useRealTimers();
      }
    });

    function Pauses() {
      const [inputId, setInputId] = useState('earlier-input-id');
      return (
        <Fragment>
          <Button onClick={() => setInputId('input-id')}>Pause again</Button>
          <ConnectScmBlock
            key={inputId}
            pendingInput={{
              id: inputId,
              input_type: 'connect_scm',
              data: {repo_name: 'acme/app', failure_reason: 'repo_not_in_sentry'},
            }}
            respondToUserInput={jest.fn()}
          />
        </Fragment>
      );
    }

    it("doesn't count a check the earlier pause started", async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      let answerEarlierCheck = () => {};
      MockApiClient.addMockResponse({
        url: REPO_ACCESS_URL,
        body: {status: 'found', connectedAccounts: []},
        asyncDelay: new Promise<void>(resolve => {
          answerEarlierCheck = resolve;
        }),
      });
      render(<Pauses />, {organization, additionalWrapper: PictureInPictureProvider});

      // The run paused again before the earlier pause's check came back.
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({
        url: REPO_ACCESS_URL,
        body: {status: 'repo_not_in_sentry', connectedAccounts: []},
        asyncDelay: new Promise<void>(() => {}),
      });
      await user.click(screen.getByRole('button', {name: 'Pause again'}));
      answerEarlierCheck();
      await act(() => jest.advanceTimersByTimeAsync(1_000));

      expect(
        screen.getByText('Checking whether Seer can access acme/app')
      ).toBeInTheDocument();
    });

    it("waits for this pause's check instead of showing the earlier answer", async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockRepoAccess('found');
      render(<Pauses />, {organization, additionalWrapper: PictureInPictureProvider});
      await waitFor(expectPopupGone);

      // The run tried the call again, it failed again, and the run paused on the same repo.
      await act(() => jest.advanceTimersByTimeAsync(60_000));
      MockApiClient.clearMockResponses();
      let answer = () => {};
      MockApiClient.addMockResponse({
        url: REPO_ACCESS_URL,
        body: {status: 'scm_account_not_connected', connectedAccounts: ['acme-labs']},
        asyncDelay: new Promise<void>(resolve => {
          answer = resolve;
        }),
      });
      await user.click(screen.getByRole('button', {name: 'Pause again'}));

      expect(
        screen.getByText('Checking whether Seer can access acme/app')
      ).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Continue'})).not.toBeInTheDocument();

      answer();
      expect(
        await screen.findByText(
          "This repo's account isn't connected to this organization. Connected: acme-labs."
        )
      ).toBeInTheDocument();
    });
  });

  describe('after a list of repos came back empty', () => {
    it('asks to connect source control, with no repo name to correct', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/config/integrations/',
        body: {providers: [GitHubIntegrationProviderFixture()]},
      });
      mockSourceControl('no_scm_integration');
      renderBlock({repoName: null});
      renderGlobalModal({organization});

      expect(
        screen.getByText('Checking whether source control is connected')
      ).toBeInTheDocument();
      expect(
        await screen.findByText("Seer can't see this organization's repos")
      ).toBeInTheDocument();
      expect(
        screen.getByText('No source control is connected to this organization.')
      ).toBeInTheDocument();
      expect(
        screen.getByText('You can also tell Seer to continue without code.')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Connect source control'}));

      expect(await screen.findByRole('dialog')).toHaveTextContent(
        "Seer can't see this organization's repos. Connect the source control account they're on."
      );
    });

    it('resumes the run once source control is connected', async () => {
      mockSourceControl('found');
      const respondToUserInput = renderBlock({repoName: null});

      await waitFor(() =>
        expect(respondToUserInput).toHaveBeenCalledWith(
          'input-id',
          {decision: 'retry'},
          {onError: expect.any(Function)}
        )
      );
      expect(screen.queryByText(/this organization's repos/)).not.toBeInTheDocument();
    });

    it('lets a member request source control', async () => {
      mockSourceControl('no_scm_integration');
      const request = MockApiClient.addMockResponse({
        url: INTEGRATION_REQUEST_URL,
        method: 'POST',
        statusCode: 201,
      });
      renderBlock({repoName: null, org: memberOrganization});

      await userEvent.click(
        await screen.findByRole('button', {name: 'Request installation'})
      );

      expect(request).toHaveBeenCalledWith(
        INTEGRATION_REQUEST_URL,
        expect.objectContaining({
          data: {
            providerType: 'category',
            providerSlug: 'source code management',
            message:
              "Seer can't see this organization's repos. No source control is connected to this organization.",
            seerInputId: 'input-id',
          },
        })
      );
    });
  });
});
