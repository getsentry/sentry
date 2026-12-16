import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {RepositoryFixture} from 'sentry-fixture/repository';

import {act, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {openModal} from '@sentry/scraps/modal';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {NON_GITHUB_HANDOFF_WARNING} from 'sentry/utils/seer/preferredAgent';
import {NON_GITHUB_PR_ITERATION_WARNING} from 'sentry/utils/seer/prIteration';

import {ProjectAddRepoModal} from './projectAddRepoModal';

describe('ProjectAddRepoModal', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture();

  function mockEndpoints() {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/repos/`,
      method: 'GET',
      body: [
        RepositoryFixture({
          id: '1',
          name: 'getsentry/sentry',
          externalId: '101',
          provider: {id: 'integrations:github', name: 'GitHub'},
          integrationId: '201',
        }),
        RepositoryFixture({
          id: '3',
          name: 'getsentry/gitlab-repo',
          externalId: '103',
          provider: {id: 'integrations:gitlab', name: 'GitLab'},
          integrationId: '203',
        }),
      ],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/projects/`,
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/coding-agents/`,
      method: 'GET',
      body: {integrations: [{id: '123', provider: 'cursor', name: 'Cursor Cloud Agent'}]},
    });
  }

  beforeEach(() => {
    ProjectsStore.loadInitialData([project]);
    mockEndpoints();
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  function openAddRepoModal(org = organization) {
    renderGlobalModal({organization: org});
    act(() => {
      openModal(modalProps => (
        <ProjectAddRepoModal {...modalProps} title="Add Project to Autofix" />
      ));
    });
  }

  async function addRepository(name: RegExp) {
    await userEvent.click(await screen.findByRole('button', {name: 'Add Repository'}));
    await userEvent.click(await screen.findByRole('option', {name}));
  }

  it('keeps the agent dropdown enabled for a GitHub repo', async () => {
    openAddRepoModal();

    expect(await screen.findByRole('combobox', {name: 'Handoff to Agent'})).toBeEnabled();

    await addRepository(/getsentry\/sentry/);

    expect(screen.getByRole('combobox', {name: 'Handoff to Agent'})).toBeEnabled();
    expect(screen.queryByText(NON_GITHUB_HANDOFF_WARNING)).not.toBeInTheDocument();
  });

  it('disables the agent dropdown and warns when a GitLab repo is added', async () => {
    openAddRepoModal();

    await addRepository(/gitlab-repo/);

    await waitFor(() =>
      expect(screen.getByRole('combobox', {name: 'Handoff to Agent'})).toBeDisabled()
    );
    expect(screen.getByText(NON_GITHUB_HANDOFF_WARNING)).toBeInTheDocument();
  });

  async function selectCodingAgent() {
    await userEvent.click(screen.getByRole('combobox', {name: 'Handoff to Agent'}));
    await userEvent.click(
      await screen.findByRole('option', {name: 'Cursor Cloud Agent'})
    );
  }

  it('hard-resets a chosen coding agent to Seer and keeps it on removal', async () => {
    openAddRepoModal();

    // The user picks a coding agent.
    await screen.findByRole('combobox', {name: 'Handoff to Agent'});
    await selectCodingAgent();
    expect(screen.getByText('Cursor Cloud Agent')).toBeInTheDocument();

    // Adding a GitLab repo forces the selection to Seer and disables it.
    await addRepository(/gitlab-repo/);
    await waitFor(() =>
      expect(screen.getByRole('combobox', {name: 'Handoff to Agent'})).toBeDisabled()
    );
    expect(screen.getByText('Seer')).toBeInTheDocument();
    expect(screen.queryByText('Cursor Cloud Agent')).not.toBeInTheDocument();

    // Removing the repo re-enables the dropdown, but the choice stays Seer — the
    // prior coding-agent selection is not restored (hard reset).
    await userEvent.click(screen.getByRole('button', {name: 'Remove repository'}));
    await waitFor(() =>
      expect(screen.getByRole('combobox', {name: 'Handoff to Agent'})).toBeEnabled()
    );
    expect(screen.getByText('Seer')).toBeInTheDocument();
    expect(screen.queryByText('Cursor Cloud Agent')).not.toBeInTheDocument();
    expect(screen.queryByText(NON_GITHUB_HANDOFF_WARNING)).not.toBeInTheDocument();
  });

  it('saves Seer as the agent when a GitLab repo is attached', async () => {
    const reposPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/repos/`,
      method: 'PUT',
    });
    const settingsPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/settings/`,
      method: 'PUT',
      body: {},
    });

    openAddRepoModal();

    // Pick the project and a coding agent that the GitLab repo must override.
    await userEvent.click(await screen.findByRole('button', {name: 'Select Project'}));
    await userEvent.click(await screen.findByRole('option', {name: /project-slug/}));
    await selectCodingAgent();

    await addRepository(/gitlab-repo/);
    await waitFor(() =>
      expect(screen.getByRole('combobox', {name: 'Handoff to Agent'})).toBeDisabled()
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save Project'}));

    await waitFor(() => expect(reposPut).toHaveBeenCalled());
    expect(settingsPut).toHaveBeenCalledWith(
      `/projects/${organization.slug}/${project.slug}/seer/settings/`,
      expect.objectContaining({data: expect.objectContaining({agent: 'seer'})})
    );
    // Auto-Iterate is only shown as off: the saved value is the user's choice.
    expect(settingsPut).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({data: expect.objectContaining({prIteration: true})})
    );
    // The reset must not carry the coding-agent integration id either.
    expect(settingsPut).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({data: expect.objectContaining({integrationId: '123'})})
    );
  });

  it('leaves automation settings alone when Automation Steps is hidden', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/repos/`,
      method: 'PUT',
    });
    const settingsPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/settings/`,
      method: 'PUT',
      body: {},
    });

    openAddRepoModal(OrganizationFixture({features: ['token-billed-seer-enabled']}));

    await userEvent.click(await screen.findByRole('button', {name: 'Select Project'}));
    await userEvent.click(await screen.findByRole('option', {name: /project-slug/}));
    await addRepository(/getsentry\/sentry/);
    expect(screen.queryByText('Automation Steps')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Save Project'}));

    await waitFor(() => expect(settingsPut).toHaveBeenCalled());
    const {data} = settingsPut.mock.calls[0][1];
    expect(data).toEqual(expect.objectContaining({agent: 'seer'}));
    expect(data).not.toHaveProperty('automationTuning');
    expect(data).not.toHaveProperty('stoppingPoint');
    expect(data).not.toHaveProperty('autoCreatePr');
  });

  it('saves automation settings when Automation Steps is shown', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/repos/`,
      method: 'PUT',
    });
    const settingsPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/settings/`,
      method: 'PUT',
      body: {},
    });

    openAddRepoModal(
      OrganizationFixture({
        features: ['token-billed-seer-enabled'],
        agenticTriageCohort: 'seat',
      })
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Select Project'}));
    await userEvent.click(await screen.findByRole('option', {name: /project-slug/}));
    await addRepository(/getsentry\/sentry/);
    expect(screen.getByText('Automation Steps')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Save Project'}));

    await waitFor(() => expect(settingsPut).toHaveBeenCalled());
    expect(settingsPut).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        data: expect.objectContaining({automationTuning: 'medium'}),
      })
    );
  });

  it('tells token-billed orgs that Seer uses linked repositories', async () => {
    openAddRepoModal(OrganizationFixture({features: ['token-billed-seer-enabled']}));

    expect(
      await screen.findByText(/Seer uses the repositories linked to your project/)
    ).toBeInTheDocument();
    expect(screen.queryByText(/Autofix requires you to attach/)).not.toBeInTheDocument();
  });

  it('starts with Auto-Iterate on PRs off for token-billed orgs', async () => {
    openAddRepoModal(OrganizationFixture({features: ['token-billed-seer-enabled']}));

    expect(
      await screen.findByRole('checkbox', {name: 'Auto-Iterate on PRs'})
    ).not.toBeChecked();
  });

  it('starts with Auto-Iterate on PRs on for other orgs', async () => {
    openAddRepoModal();

    expect(
      await screen.findByRole('checkbox', {name: 'Auto-Iterate on PRs'})
    ).toBeChecked();
  });

  it('tells other orgs to attach repositories for Autofix', async () => {
    openAddRepoModal();

    expect(await screen.findByText(/Autofix requires you to attach/)).toBeInTheDocument();
    expect(
      screen.queryByText(/Seer uses the repositories linked to your project/)
    ).not.toBeInTheDocument();
  });

  it('shows Auto-Iterate on PRs off and disabled until a github.com repo is added', async () => {
    openAddRepoModal();

    const getToggle = () => screen.getByRole('checkbox', {name: 'Auto-Iterate on PRs'});
    expect(
      await screen.findByRole('checkbox', {name: 'Auto-Iterate on PRs'})
    ).toBeChecked();

    await addRepository(/gitlab-repo/);

    await waitFor(() => expect(getToggle()).toBeDisabled());
    expect(getToggle()).not.toBeChecked();
    await userEvent.hover(await screen.findByRole('img', {name: 'Disabled'}));
    expect(await screen.findByText(NON_GITHUB_PR_ITERATION_WARNING)).toBeInTheDocument();

    // The user's choice comes back once a github.com repo is added.
    await addRepository(/getsentry\/sentry/);
    await waitFor(() => expect(getToggle()).toBeEnabled());
    expect(getToggle()).toBeChecked();
    expect(screen.queryByRole('img', {name: 'Disabled'})).not.toBeInTheDocument();
  });
});
