import {focusManager} from '@tanstack/react-query';
import {GitHubIntegrationFixture} from 'sentry-fixture/githubIntegration';
import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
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
import {toast} from '@sentry/scraps/toast';

import * as pipelineModal from 'sentry/components/pipeline/modal';
import {trackAnalytics} from 'sentry/utils/analytics';

import {openConnectScmModal, useConnectScmModalFromUrl} from './connectScmModal';

jest.mock('sentry/utils/analytics');

const organization = OrganizationFixture();
const withPrompt = OrganizationFixture({features: ['ask-seer-scm-connect-prompt']});

function mockRepoAccess(status: string, repoName = 'acme/app') {
  return MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/seer/repo-access/`,
    body: {status, connectedAccounts: []},
    match: [MockApiClient.matchQuery({repoName})],
  });
}

function mockInstallPipeline() {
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
}

async function finishInstall() {
  await userEvent.click(await screen.findByRole('button', {name: 'Add GitHub'}));
  await userEvent.click(screen.getByRole('button', {name: 'Finish install'}));
}

describe('ConnectScmModal after the install', () => {
  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/config/integrations/`,
      body: {providers: [GitHubIntegrationProviderFixture()]},
    });
    mockInstallPipeline();
  });

  describe('while the repos sync', () => {
    afterEach(() => {
      try {
        cleanup();
        act(() => jest.runOnlyPendingTimers());
      } finally {
        jest.useRealTimers();
      }
    });

    it('keeps waiting after a transient refetch error', async () => {
      jest.useFakeTimers();
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      const initialCheck = mockRepoAccess('repos_syncing');
      renderGlobalModal({organization});
      act(() => openConnectScmModal({organization, repoName: 'acme/app'}));

      await user.click(await screen.findByRole('button', {name: 'Add GitHub'}));
      await user.click(screen.getByRole('button', {name: 'Finish install'}));
      await act(() => jest.advanceTimersByTimeAsync(1_000));
      expect(initialCheck).toHaveBeenCalledTimes(1);
      expect(screen.getByText(/Getting your repos from GitHub/)).toBeInTheDocument();

      const failedCheck = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/repo-access/`,
        statusCode: 500,
        match: [MockApiClient.matchQuery({repoName: 'acme/app'})],
      });
      await act(() => jest.advanceTimersByTimeAsync(5_000));

      expect(failedCheck).toHaveBeenCalledTimes(1);
      expect(screen.getByText(/Getting your repos from GitHub/)).toBeInTheDocument();
      expect(screen.queryByText(/check that Sentry has access/)).not.toBeInTheDocument();
    });
  });

  it('shows an error instead of suggesting a permissions change for an ambiguous repo', async () => {
    mockRepoAccess('repo_ambiguous');
    renderGlobalModal({organization});
    act(() => openConnectScmModal({organization, repoName: 'acme/app'}));

    await finishInstall();

    expect(
      await screen.findByText("Seer couldn't open this repository.")
    ).toBeInTheDocument();
    expect(screen.queryByText(/check that Sentry has access/)).not.toBeInTheDocument();
  });

  it('says the import failed instead of suggesting a permissions change', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/repo-access/`,
      body: {status: 'repo_not_in_sentry', connectedAccounts: [], syncFailure: 'failed'},
      match: [MockApiClient.matchQuery({repoName: 'acme/app'})],
    });
    renderGlobalModal({organization});
    act(() => openConnectScmModal({organization, repoName: 'acme/app'}));

    await finishInstall();

    expect(
      await screen.findByText("Sentry couldn't finish importing repositories.")
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Go to repositories'})).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/repos/`
    );
    expect(screen.queryByText(/check that Sentry has access/)).not.toBeInTheDocument();
  });

  it("says when Seer still can't access the repo, and closes once it can", async () => {
    mockRepoAccess('repo_not_in_sentry');
    renderGlobalModal({organization});
    act(() => openConnectScmModal({organization, repoName: 'acme/app'}));

    await finishInstall();

    expect(await screen.findByText(/Seer still can't access/)).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Check again'})).not.toBeInTheDocument();

    mockRepoAccess('found');
    act(() => focusManager.setFocused(false));
    act(() => focusManager.setFocused(true));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    focusManager.setFocused(undefined);
  });

  it('with no repo, closes once Seer can re-list the repos', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/repo-access/`,
      body: {status: 'found', connectedAccounts: []},
    });
    renderGlobalModal({organization});
    act(() => openConnectScmModal({organization, repoName: null}));

    expect(
      await screen.findByText(
        "Seer can't see this organization's repos. Connect the source control account they're on."
      )
    ).toBeInTheDocument();

    await finishInstall();

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });
});

it('offers Cursor Origin when Seer supports it for the org', async () => {
  const org = OrganizationFixture({features: ['seer-cursor-origin-support']});
  MockApiClient.addMockResponse({
    url: `/organizations/${org.slug}/config/integrations/`,
    body: {
      providers: [
        GitHubIntegrationProviderFixture(),
        GitHubIntegrationProviderFixture({key: 'cursor_origin', name: 'Cursor Origin'}),
      ],
    },
  });
  mockRepoAccess('no_scm_integration');
  renderGlobalModal({organization: org});
  act(() => openConnectScmModal({organization: org, repoName: 'acme/app'}));

  await userEvent.click(await screen.findByRole('button', {name: 'More providers'}));

  expect(
    await screen.findByRole('menuitemradio', {name: 'Cursor Origin'})
  ).toBeInTheDocument();
});

describe('useConnectScmModalFromUrl', () => {
  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/config/integrations/`,
      body: {providers: [GitHubIntegrationProviderFixture()]},
    });
  });

  function ConnectScmModalFromUrl() {
    useConnectScmModalFromUrl();
    return null;
  }

  function renderFromUrl(
    query: Record<string, string>,
    org: ReturnType<typeof OrganizationFixture> = withPrompt
  ) {
    renderGlobalModal({organization: org});
    return render(<ConnectScmModalFromUrl />, {
      organization: org,
      initialRouterConfig: {
        location: {pathname: `/settings/${org.slug}/integrations/`, query},
      },
    });
  }

  it('opens for the repo the URL names, then takes the repo out of the URL', async () => {
    mockRepoAccess('scm_account_not_connected', 'acme-labs/app');
    const {router} = renderFromUrl({
      category: 'source code management',
      connectScmRepo: 'acme-labs/app',
    });

    expect(await screen.findByRole('button', {name: 'Add GitHub'})).toBeInTheDocument();
    expect(screen.getByText('acme-labs/app')).toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenCalledWith(
      'seer.explorer.connect_scm_modal.opened',
      expect.objectContaining({source: 'link', has_repo: true, input_id: null})
    );
    await waitFor(() =>
      expect(router.location.query).toEqual({category: 'source code management'})
    );
  });

  it('says Seer can already access the repo instead of opening', async () => {
    const success = jest.spyOn(toast, 'success');
    mockRepoAccess('found', 'acme-labs/app');
    renderFromUrl({connectScmRepo: 'acme-labs/app'});

    await waitFor(() =>
      expect(success).toHaveBeenCalledWith('Seer can already access acme-labs/app.')
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trackAnalytics).not.toHaveBeenCalledWith(
      'seer.explorer.connect_scm_modal.opened',
      expect.anything()
    );
  });

  it('says source control is connected instead of opening while the repos import', async () => {
    const success = jest.spyOn(toast, 'success');
    mockRepoAccess('repos_syncing', 'acme-labs/app');
    renderFromUrl({connectScmRepo: 'acme-labs/app'});

    await waitFor(() =>
      expect(success).toHaveBeenCalledWith(
        'Source control is already connected. Sentry is still importing repositories.'
      )
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('says once Seer can access the repo after the install', async () => {
    const success = jest.spyOn(toast, 'success');
    mockInstallPipeline();
    mockRepoAccess('scm_account_not_connected', 'acme-labs/app');
    renderFromUrl({connectScmRepo: 'acme-labs/app'});

    expect(await screen.findByRole('button', {name: 'Add GitHub'})).toBeInTheDocument();
    mockRepoAccess('found', 'acme-labs/app');
    await finishInstall();

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(success).toHaveBeenCalledWith('Seer can access acme-labs/app now.');
  });

  it("opens anyway when it can't check", async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/repo-access/`,
      statusCode: 500,
      body: {},
    });
    renderFromUrl({connectScmRepo: 'acme-labs/app'});

    expect(await screen.findByRole('button', {name: 'Add GitHub'})).toBeInTheDocument();
  });

  it('opens with no repo when the URL names none', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/repo-access/`,
      body: {status: 'no_scm_integration', connectedAccounts: []},
    });
    renderFromUrl({connectScmRepo: ''});

    expect(await screen.findByRole('button', {name: 'Add GitHub'})).toBeInTheDocument();
    expect(
      screen.getByText(
        "Seer can't see this organization's repos. Connect the source control account they're on."
      )
    ).toBeInTheDocument();
  });

  it("lets a member, who can't install integrations, request them", async () => {
    const member = OrganizationFixture({
      access: ['org:read'],
      features: ['ask-seer-scm-connect-prompt'],
    });
    mockRepoAccess('scm_account_not_connected', 'acme-labs/app');
    const request = MockApiClient.addMockResponse({
      url: `/organizations/${member.slug}/integration-requests/`,
      method: 'POST',
    });
    const {router} = renderFromUrl({connectScmRepo: 'acme-labs/app'}, member);

    await userEvent.click(
      await screen.findByRole('button', {name: 'Request installation'})
    );
    expect(
      await screen.findByRole('button', {name: 'Installation requested'})
    ).toBeDisabled();
    expect(request).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        data: expect.objectContaining({repoName: 'acme-labs/app'}),
      })
    );
    expect(screen.queryByRole('button', {name: 'Add GitHub'})).not.toBeInTheDocument();
    await waitFor(() => expect(router.location.query).toEqual({}));
  });

  it("lets a member request access when only the repo isn't in Sentry", async () => {
    const member = OrganizationFixture({
      access: ['org:read'],
      features: ['ask-seer-scm-connect-prompt'],
    });
    mockRepoAccess('repo_not_in_sentry', 'acme-labs/app');
    const request = MockApiClient.addMockResponse({
      url: `/organizations/${member.slug}/integration-requests/`,
      method: 'POST',
    });
    renderFromUrl({connectScmRepo: 'acme-labs/app'}, member);

    await userEvent.click(await screen.findByRole('button', {name: 'Request access'}));
    expect(await screen.findByRole('button', {name: 'Access requested'})).toBeDisabled();
    expect(request).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        data: expect.objectContaining({
          repoName: 'acme-labs/app',
          failureReason: 'repo_not_in_sentry',
        }),
      })
    );
  });

  it.each([
    {
      problem: 'the repo import failed',
      access: {status: 'repo_not_in_sentry', syncFailure: 'failed'},
      message: "Sentry couldn't finish importing repositories.",
    },
    {
      problem: 'the repo is ambiguous',
      access: {status: 'repo_ambiguous'},
      message: "Seer couldn't open this repository.",
    },
  ])(
    'shows a member an error instead of offering a request when $problem',
    async ({access, message}) => {
      const error = jest.spyOn(toast, 'error');
      const member = OrganizationFixture({
        access: ['org:read'],
        features: ['ask-seer-scm-connect-prompt'],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${member.slug}/seer/repo-access/`,
        body: {connectedAccounts: [], ...access},
      });
      renderFromUrl({connectScmRepo: 'acme-labs/app'}, member);

      await waitFor(() => expect(error).toHaveBeenCalledWith(message));
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    }
  );

  it("doesn't open without the Seer chat's source control prompt", async () => {
    const {router} = renderFromUrl({connectScmRepo: 'acme-labs/app'}, organization);

    await waitFor(() => expect(router.location.query).toEqual({}));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
