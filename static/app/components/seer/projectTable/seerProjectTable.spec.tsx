import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {NON_GITHUB_PR_ITERATION_WARNING} from 'sentry/utils/seer/prIteration';

import {SeerProjectTable} from './seerProjectTable';

// jsdom has no layout, so the virtualizer would render zero rows. Force it to
// render a row per item so the table body is present.
jest.mock('@tanstack/react-virtual', () => ({
  ...jest.requireActual('@tanstack/react-virtual'),
  useVirtualizer: ({count}: {count: number}) => ({
    getVirtualItems: () =>
      Array.from({length: count}, (_, index) => ({
        key: index,
        index,
        start: index * 41,
        end: (index + 1) * 41,
        size: 41,
        lane: 0,
      })),
    getTotalSize: () => count * 41,
    measure: () => {},
    measureElement: () => {},
  }),
}));

describe('SeerProjectTable', () => {
  const organization = OrganizationFixture({access: ['org:write']});
  const project = ProjectFixture({id: '2', slug: 'project-slug'});

  // Replaces the project's settings row; the latest mock wins.
  function mockProjectSettings(overrides: Record<string, unknown>) {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/projects/`,
      body: [
        {
          projectId: '2',
          projectSlug: 'project-slug',
          agent: 'seer',
          integrationId: null,
          stoppingPoint: 'root_cause',
          autoCreatePr: null,
          automationTuning: 'off',
          scannerAutomation: false,
          openPrs: false,
          prIteration: true,
          reposCount: 1,
          ...overrides,
        },
      ],
    });
  }

  function mockBaseEndpoints() {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/coding-agents/`,
      body: {integrations: [{id: '123', provider: 'cursor', name: 'Cursor Cloud Agent'}]},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/projects/`,
      body: [
        {
          projectId: '2',
          projectSlug: 'project-slug',
          agent: 'seer',
          integrationId: null,
          stoppingPoint: 'root_cause',
          autoCreatePr: null,
          automationTuning: 'off',
          scannerAutomation: false,
          openPrs: false,
          prIteration: true,
          reposCount: 1,
        },
      ],
    });
  }

  function makeRepo(provider: string, id: string) {
    return {
      id,
      repositoryId: id,
      branchName: '',
      branchOverrides: [],
      instructions: '',
      externalId: `10${id}`,
      integrationId: `20${id}`,
      name: 'sentry',
      organizationId: '',
      owner: 'getsentry',
      provider,
    };
  }

  function mockProjectRepos(provider: string) {
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/repos/`,
      body: [makeRepo(provider, '1')],
    });
  }

  beforeEach(() => {
    ProjectsStore.loadInitialData([project]);
    mockBaseEndpoints();
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
    jest.restoreAllMocks();
  });

  it('blocks coding-agent handoff and warns for a project with a non-GitHub repo', async () => {
    mockProjectRepos('gitlab');
    const settingsPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/settings/`,
      method: 'PUT',
    });
    const errorSpy = jest.spyOn(toast, 'error');

    render(<SeerProjectTable />, {organization});

    // The agent dropdown renders its current value, "Seer".
    await userEvent.click(await screen.findByText('Seer'));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Cursor Cloud Agent'})
    );

    await waitFor(() =>
      expect(errorSpy).toHaveBeenCalledWith(
        'Only the Seer agent is supported for non-GitHub repositories.'
      )
    );
    // The change is never committed or persisted.
    expect(settingsPut).not.toHaveBeenCalled();
    expect(screen.getByText('Seer')).toBeInTheDocument();
    expect(screen.queryByText('Cursor Cloud Agent')).not.toBeInTheDocument();
  });

  it('blocks handoff when a non-GitHub repo is only on a later page', async () => {
    const reposUrl = `/projects/${organization.slug}/${project.slug}/seer/repos/`;
    // Page 1 is all GitHub and points to a `next` page via the Link header.
    MockApiClient.addMockResponse({
      url: reposUrl,
      body: [makeRepo('github', '1')],
      headers: {
        Link: `<${reposUrl}?cursor=0:100:0>; rel="next"; results="true"; cursor="0:100:0"`,
      },
    });
    // Page 2 carries the GitLab repo and terminates pagination.
    MockApiClient.addMockResponse({
      url: reposUrl,
      body: [makeRepo('gitlab', '2')],
      headers: {
        Link: `<${reposUrl}?cursor=0:200:0>; rel="next"; results="false"; cursor="0:200:0"`,
      },
      match: [MockApiClient.matchQuery({cursor: '0:100:0'})],
    });
    const settingsPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/settings/`,
      method: 'PUT',
    });
    const errorSpy = jest.spyOn(toast, 'error');

    render(<SeerProjectTable />, {organization});

    await userEvent.click(await screen.findByText('Seer'));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Cursor Cloud Agent'})
    );

    // The guard drains every page, so the second-page GitLab repo still blocks.
    await waitFor(() =>
      expect(errorSpy).toHaveBeenCalledWith(
        'Only the Seer agent is supported for non-GitHub repositories.'
      )
    );
    expect(settingsPut).not.toHaveBeenCalled();
    expect(screen.getByText('Seer')).toBeInTheDocument();
  });

  it('allows coding-agent handoff for a GitHub-only project', async () => {
    mockProjectRepos('github');
    const settingsPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/settings/`,
      method: 'PUT',
    });
    const errorSpy = jest.spyOn(toast, 'error');

    render(<SeerProjectTable />, {organization});

    await userEvent.click(await screen.findByText('Seer'));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Cursor Cloud Agent'})
    );

    // The check passes, so the selection is persisted and no warning is shown.
    await waitFor(() => expect(settingsPut).toHaveBeenCalled());
    expect(errorSpy).not.toHaveBeenCalled();
  });

  it('disables PR iteration with a tooltip for a project with only GitLab repos', async () => {
    mockProjectSettings({repoProviders: ['integrations:gitlab']});

    render(<SeerProjectTable />, {organization});

    const toggle = await screen.findByRole('checkbox', {
      name: 'Auto-iterate on PRs for project-slug',
    });
    expect(toggle).toBeDisabled();
    // Shown as off, whatever is saved.
    expect(toggle).not.toBeChecked();
    const row = within(getRow('project-slug'));
    await userEvent.hover(row.getByRole('img', {name: 'Disabled'}));
    expect(await screen.findByText(NON_GITHUB_PR_ITERATION_WARNING)).toBeInTheDocument();
  });

  it('keeps PR iteration available for a project with a github.com repo', async () => {
    mockProjectSettings({repoProviders: ['integrations:github', 'integrations:gitlab']});

    render(<SeerProjectTable />, {organization});

    const toggle = await screen.findByRole('checkbox', {
      name: 'Auto-iterate on PRs for project-slug',
    });
    expect(toggle).toBeEnabled();
    expect(
      within(getRow('project-slug')).queryByRole('img', {name: 'Disabled'})
    ).not.toBeInTheDocument();
  });

  it('saves the PR iteration switch for a project', async () => {
    // The default mock row omits `repoProviders`, which also verifies the
    // switch stays enabled until the backend sends that field.
    const settingsPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/seer/settings/`,
      method: 'PUT',
    });

    render(<SeerProjectTable />, {organization});

    expect(await screen.findByText('Auto-Iterate on PRs')).toBeInTheDocument();
    await chooseRowPrIteration('project-slug', 'Off');

    await waitFor(() =>
      expect(settingsPut).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {prIteration: false}})
      )
    );
  });

  /**
   * Sets up two projects whose settings live in `server.settings`. The list,
   * bulk-save and row-save mocks all read and write that array, so a refetch
   * after a save sees the change, like a real server.
   */
  function mockTwoProjects() {
    const otherProject = ProjectFixture({id: '3', slug: 'other-project'});
    ProjectsStore.loadInitialData([project, otherProject]);
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/coding-agents/`,
      body: {integrations: []},
    });
    const baseSetting = {
      agent: 'seer',
      integrationId: null,
      autoCreatePr: null,
      automationTuning: 'medium',
      scannerAutomation: false,
      openPrs: false,
      reposCount: 1,
    };
    const server = {
      settings: [
        {
          ...baseSetting,
          projectId: '2',
          projectSlug: 'project-slug',
          stoppingPoint: 'root_cause',
          prIteration: true,
        },
        {
          ...baseSetting,
          projectId: '3',
          projectSlug: 'other-project',
          stoppingPoint: 'code_changes',
          prIteration: false,
        },
      ],
    };
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/projects/`,
      body: () => server.settings,
    });
    const bulkPut = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/projects/`,
      method: 'PUT',
      body: (_url: string, options: {data: Record<string, unknown>}) => {
        const {query: _query, ...updates} = options.data;
        server.settings = server.settings.map(setting => ({...setting, ...updates}));
        return {};
      },
    });
    const rowPuts = Object.fromEntries(
      ['project-slug', 'other-project'].map(slug => [
        slug,
        MockApiClient.addMockResponse({
          url: `/projects/${organization.slug}/${slug}/seer/settings/`,
          method: 'PUT',
          body: (_url: string, options: {data: Record<string, unknown>}) => {
            server.settings = server.settings.map(setting =>
              setting.projectSlug === slug ? {...setting, ...options.data} : setting
            );
            return {};
          },
        }),
      ])
    );
    return {server, bulkPut, rowPuts};
  }

  /**
   * Returns a promise to pass as a mock's `asyncDelay`, plus a function that
   * lets the response through.
   */
  function makeDelay() {
    let release = () => {};
    const promise = new Promise<void>(resolve => {
      release = resolve;
    });
    return {promise, release};
  }

  async function selectAllProjects() {
    // The first checkbox in the table is the header's "select all".
    await userEvent.click(screen.getAllByRole('checkbox')[0]!);
  }

  function getRowPrIterationSwitch(slug: string) {
    return screen.getByRole('checkbox', {name: `Auto-iterate on PRs for ${slug}`});
  }

  function getRow(slug: string) {
    return screen.getByRole('row', {name: new RegExp(slug)});
  }

  async function chooseRowPrIteration(slug: string, label: 'On' | 'Off') {
    const toggle = await screen.findByRole('checkbox', {
      name: `Auto-iterate on PRs for ${slug}`,
    });
    if ((toggle as HTMLInputElement).checked !== (label === 'On')) {
      await userEvent.click(toggle);
    }
  }

  async function chooseBulkPrIteration(label: 'On' | 'Off') {
    const bulkMenu = await screen.findByRole('button', {name: 'Auto-Iterate on PRs'});
    await waitFor(() => expect(bulkMenu).toBeEnabled());
    await userEvent.click(bulkMenu);
    await userEvent.click(await screen.findByRole('menuitemradio', {name: label}));
  }

  it('sets PR iteration for all selected projects', async () => {
    const {bulkPut} = mockTwoProjects();

    render(<SeerProjectTable />, {organization});

    await screen.findByRole('checkbox', {name: 'Auto-iterate on PRs for other-project'});
    await selectAllProjects();

    await chooseBulkPrIteration('Off');
    await waitFor(() =>
      expect(bulkPut).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({data: expect.objectContaining({prIteration: false})})
      )
    );
    await waitFor(() =>
      expect(getRowPrIterationSwitch('project-slug')).not.toBeChecked()
    );
    expect(getRowPrIterationSwitch('other-project')).not.toBeChecked();

    await chooseBulkPrIteration('On');
    await waitFor(() =>
      expect(bulkPut).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({data: expect.objectContaining({prIteration: true})})
      )
    );
    await waitFor(() => expect(getRowPrIterationSwitch('project-slug')).toBeChecked());
    expect(getRowPrIterationSwitch('other-project')).toBeChecked();
  });

  it('updates a PR iteration switch that was already changed when the bulk menu is used', async () => {
    const {bulkPut, rowPuts} = mockTwoProjects();

    render(<SeerProjectTable />, {organization});

    // Turn other-project's row on by hand.
    await chooseRowPrIteration('other-project', 'On');
    await waitFor(() =>
      expect(rowPuts['other-project']).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {prIteration: true}})
      )
    );

    await selectAllProjects();
    await chooseBulkPrIteration('Off');
    await waitFor(() =>
      expect(bulkPut).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({data: expect.objectContaining({prIteration: false})})
      )
    );

    // Both rows, including the one changed by hand, now show the bulk value.
    await waitFor(() =>
      expect(getRowPrIterationSwitch('other-project')).not.toBeChecked()
    );
    expect(getRowPrIterationSwitch('project-slug')).not.toBeChecked();
  });

  it('updates an automation steps dropdown that was already changed when the bulk menu is used', async () => {
    const {bulkPut, rowPuts} = mockTwoProjects();

    render(<SeerProjectTable />, {organization});

    // Change project-slug's row from "Root Cause" to "PR drafted".
    await userEvent.click(await screen.findByText('Stop after Root Cause'));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Stop after PR drafted'})
    );
    await waitFor(() =>
      expect(rowPuts['project-slug']).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({stoppingPoint: 'open_pr'}),
        })
      )
    );

    await selectAllProjects();
    const bulkMenu = await screen.findByRole('button', {name: 'Automation Steps'});
    await waitFor(() => expect(bulkMenu).toBeEnabled());
    await userEvent.click(bulkMenu);
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Stop after Plan'})
    );
    await waitFor(() =>
      expect(bulkPut).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({stoppingPoint: 'code_changes'}),
        })
      )
    );

    // Both rows, including the one changed by hand, now show the bulk value.
    await waitFor(() => expect(screen.getAllByText('Stop after Plan')).toHaveLength(2));
    expect(screen.queryByText('Stop after PR drafted')).not.toBeInTheDocument();
  });

  it('marks a row PR iteration switch invalid when its save fails', async () => {
    mockTwoProjects();
    const failedPut = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project-slug/seer/settings/`,
      method: 'PUT',
      statusCode: 500,
    });

    render(<SeerProjectTable />, {organization});

    await chooseRowPrIteration('project-slug', 'Off');
    await waitFor(() => expect(failedPut).toHaveBeenCalled());

    // The row keeps its form through its own save, so the form can show that
    // the save failed.
    await waitFor(() =>
      expect(getRowPrIterationSwitch('project-slug')).toHaveAttribute(
        'aria-invalid',
        'true'
      )
    );
  });

  it('keeps a row PR iteration switch in place while its own save is in flight', async () => {
    mockTwoProjects();
    const delay = makeDelay();
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project-slug/seer/settings/`,
      method: 'PUT',
      asyncDelay: delay.promise,
    });

    render(<SeerProjectTable />, {organization});

    const rowToggle = await screen.findByRole('checkbox', {
      name: 'Auto-iterate on PRs for project-slug',
    });
    await chooseRowPrIteration('project-slug', 'Off');

    // The change writes the new value into the table's data straight away. The
    // row must keep the same dropdown through that, because the dropdown's form
    // is what shows an error if the save then fails.
    await waitFor(() =>
      expect(getRowPrIterationSwitch('project-slug')).not.toBeChecked()
    );
    expect(rowToggle).toBeInTheDocument();

    delay.release();
    await waitFor(() => expect(rowToggle).toBeEnabled());
    expect(rowToggle).toBeInTheDocument();
  });

  it('disables the bulk controls while a row is saving', async () => {
    mockTwoProjects();
    const delay = makeDelay();
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project-slug/seer/settings/`,
      method: 'PUT',
      asyncDelay: delay.promise,
    });

    render(<SeerProjectTable />, {organization});

    await screen.findByRole('checkbox', {name: 'Auto-iterate on PRs for project-slug'});
    await selectAllProjects();
    const bulkMenu = await screen.findByRole('button', {name: 'Auto-Iterate on PRs'});
    expect(bulkMenu).toBeEnabled();

    await chooseRowPrIteration('project-slug', 'Off');

    await waitFor(() => expect(bulkMenu).toBeDisabled());
    expect(screen.getByRole('button', {name: 'Automation Steps'})).toBeDisabled();

    delay.release();
    await waitFor(() => expect(bulkMenu).toBeEnabled());
    expect(screen.getByRole('button', {name: 'Automation Steps'})).toBeEnabled();
  });

  it('disables the bulk controls while a bulk edit is saving', async () => {
    mockTwoProjects();
    const delay = makeDelay();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/projects/`,
      method: 'PUT',
      asyncDelay: delay.promise,
    });

    render(<SeerProjectTable />, {organization});

    await screen.findByRole('checkbox', {name: 'Auto-iterate on PRs for other-project'});
    await selectAllProjects();
    await chooseBulkPrIteration('Off');

    const bulkMenu = screen.getByRole('button', {name: 'Auto-Iterate on PRs'});
    await waitFor(() => expect(bulkMenu).toBeDisabled());
    expect(screen.getByRole('button', {name: 'Automation Steps'})).toBeDisabled();

    delay.release();
    await waitFor(() => expect(bulkMenu).toBeEnabled());
    expect(screen.getByRole('button', {name: 'Automation Steps'})).toBeEnabled();
  });

  it('disables the row controls while a bulk edit is saving', async () => {
    mockTwoProjects();
    const delay = makeDelay();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/projects/`,
      method: 'PUT',
      asyncDelay: delay.promise,
    });

    render(<SeerProjectTable />, {organization});

    await screen.findByRole('checkbox', {name: 'Auto-iterate on PRs for other-project'});
    await selectAllProjects();
    await chooseBulkPrIteration('Off');

    await waitFor(() => expect(getRowPrIterationSwitch('other-project')).toBeDisabled());

    delay.release();
    await waitFor(() => expect(getRowPrIterationSwitch('other-project')).toBeEnabled());
  });

  it('leaves the built-in repos filter out of the selection banner', async () => {
    render(<SeerProjectTable />, {organization});

    await screen.findByRole('checkbox', {name: 'Auto-iterate on PRs for project-slug'});
    // The first checkbox in the table is the header's "select all".
    await userEvent.click(screen.getAllByRole('checkbox')[0]!);

    expect(await screen.findByText('Selected 1 project.')).toBeInTheDocument();
    expect(screen.queryByText(/reposCount/)).not.toBeInTheDocument();
  });

  it('disables adding a project without organization write access', async () => {
    render(<SeerProjectTable />, {
      organization: OrganizationFixture({slug: organization.slug, access: []}),
    });

    expect(await screen.findByRole('button', {name: 'Add Project'})).toBeDisabled();
  });

  describe('Open PRs toggle', () => {
    const singleRunOrg = OrganizationFixture({
      access: ['org:write'],
      features: ['autofix-single-run'],
    });

    it('shows an Open PRs switch per project next to Automation Steps', async () => {
      const {rowPuts} = mockTwoProjects();

      render(<SeerProjectTable />, {organization: singleRunOrg});

      const toggle = await screen.findByRole('checkbox', {
        name: 'Open PRs for project-slug',
      });
      expect(toggle).not.toBeChecked();
      expect(screen.getByText('Automation Steps')).toBeInTheDocument();

      await userEvent.click(toggle);
      await waitFor(() =>
        expect(rowPuts['project-slug']).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({data: {openPrs: true}})
        )
      );
    });

    it('turns Open PRs off for all selected projects', async () => {
      const {bulkPut} = mockTwoProjects();

      render(<SeerProjectTable />, {organization: singleRunOrg});

      await screen.findByRole('checkbox', {name: 'Open PRs for other-project'});
      await selectAllProjects();
      const bulkMenu = await screen.findByRole('button', {name: 'Open PRs'});
      await waitFor(() => expect(bulkMenu).toBeEnabled());
      await userEvent.click(bulkMenu);
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Off'}));

      await waitFor(() =>
        expect(bulkPut).toHaveBeenLastCalledWith(
          expect.anything(),
          expect.objectContaining({data: expect.objectContaining({openPrs: false})})
        )
      );
    });
  });

  describe('Automation Steps', () => {
    it('shows Automation Steps to orgs that are not token-billed', async () => {
      render(<SeerProjectTable />, {organization});

      expect(await screen.findByText('Auto-Iterate on PRs')).toBeInTheDocument();
      expect(screen.getByText('Automation Steps')).toBeInTheDocument();
    });

    it('shows Automation Steps to token-billed orgs in an agentic triage cohort', async () => {
      render(<SeerProjectTable />, {
        organization: OrganizationFixture({
          access: ['org:write'],
          features: ['token-billed-seer-enabled'],
          agenticTriageCohort: 'seat',
        }),
      });

      expect(await screen.findByText('Auto-Iterate on PRs')).toBeInTheDocument();
      expect(screen.getByText('Automation Steps')).toBeInTheDocument();
    });

    it('hides Automation Steps from token-billed orgs without a cohort', async () => {
      render(<SeerProjectTable />, {
        organization: OrganizationFixture({
          access: ['org:write'],
          features: ['token-billed-seer-enabled'],
          agenticTriageCohort: null,
        }),
      });

      expect(await screen.findByText('Auto-Iterate on PRs')).toBeInTheDocument();
      expect(screen.queryByText('Automation Steps')).not.toBeInTheDocument();
      await selectAllProjects();
      expect(
        screen.queryByRole('button', {name: 'Automation Steps'})
      ).not.toBeInTheDocument();
    });
  });

  describe('empty state', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/projects/`,
        body: [],
      });
    });

    it('asks token-billed orgs to link a repository', async () => {
      render(<SeerProjectTable />, {
        organization: OrganizationFixture({
          slug: organization.slug,
          access: ['org:write'],
          features: ['token-billed-seer-enabled'],
        }),
      });

      expect(
        await screen.findByText(
          'Link a repository to a project so Seer can read your code.'
        )
      ).toBeInTheDocument();
    });

    it('asks other orgs to add projects for Autofix', async () => {
      render(<SeerProjectTable />, {organization});

      expect(
        await screen.findByText(
          'Add projects here in order to enable Autofix. Each project must be associated with a repository in order for Autofix to work.'
        )
      ).toBeInTheDocument();
    });
  });
});
