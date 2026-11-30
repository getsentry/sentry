import {focusManager} from '@tanstack/react-query';
import {GitHubIntegrationFixture} from 'sentry-fixture/githubIntegration';
import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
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

  it('waits while the repos sync', async () => {
    mockRepoAccess('repos_syncing');
    renderGlobalModal({organization});
    act(() => openConnectScmModal({organization, repoName: 'acme/app'}));

    await finishInstall();

    expect(await screen.findByText(/Getting your repos from GitHub/)).toBeInTheDocument();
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

  it("doesn't open for a member, who can't install integrations", async () => {
    const member = OrganizationFixture({
      access: ['org:read'],
      features: ['ask-seer-scm-connect-prompt'],
    });
    const {router} = renderFromUrl({connectScmRepo: 'acme-labs/app'}, member);

    await waitFor(() => expect(router.location.query).toEqual({}));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it("doesn't open without the Seer chat's source control prompt", async () => {
    const {router} = renderFromUrl({connectScmRepo: 'acme-labs/app'}, organization);

    await waitFor(() => expect(router.location.query).toEqual({}));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
