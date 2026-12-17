import {DebugFileFixture} from 'sentry-fixture/debugFile';
import {DetailedProjectFixture} from 'sentry-fixture/project';
import {SourceMapArchiveFixture} from 'sentry-fixture/sourceMapArchive';
import {SourceMapsDebugIDBundlesFixture} from 'sentry-fixture/sourceMapsDebugIDBundles';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {SourceMapsList} from './sourceMapsList';

function renderReleaseBundlesMockRequests({
  orgSlug,
  projectSlug,
  empty,
  deprecationDate,
}: {
  orgSlug: string;
  projectSlug: string;
  deprecationDate?: string;
  empty?: boolean;
}) {
  const sourceMaps = MockApiClient.addMockResponse({
    url: `/projects/${orgSlug}/${projectSlug}/files/source-maps/`,
    body: empty
      ? []
      : [
          SourceMapArchiveFixture(),
          SourceMapArchiveFixture({
            id: 2,
            name: 'abc',
            fileCount: 3,
            date: '2023-05-06T13:41:00Z',
          }),
        ],
    headers: deprecationDate ? {'X-Sentry-Deprecation-Date': deprecationDate} : {},
  });

  MockApiClient.addMockResponse({url: `/organizations/${orgSlug}/releases/`, body: []});

  return {sourceMaps};
}

function renderDebugIdBundlesMockRequests({
  orgSlug,
  projectSlug,
  empty,
}: {
  orgSlug: string;
  projectSlug: string;
  empty?: boolean;
}) {
  const artifactBundles = MockApiClient.addMockResponse({
    url: `/projects/${orgSlug}/${projectSlug}/files/artifact-bundles/`,
    body: empty ? [] : SourceMapsDebugIDBundlesFixture(),
  });

  const artifactBundlesDeletion = MockApiClient.addMockResponse({
    url: `/projects/${orgSlug}/${projectSlug}/files/artifact-bundles/`,
    method: 'DELETE',
  });

  return {artifactBundles, artifactBundlesDeletion};
}

function mockWasmSourceMapsRequests({
  orgSlug,
  projectSlug,
  body = [],
  pending = false,
}: {
  orgSlug: string;
  projectSlug: string;
  body?: unknown[];
  /** Never answer, like a slow request on a project with many debug files. */
  pending?: boolean;
}) {
  return MockApiClient.addMockResponse({
    url: `/projects/${orgSlug}/${projectSlug}/files/dsyms/`,
    match: [MockApiClient.matchQuery({file_formats: 'wasmsourcemap'})],
    body,
    ...(pending ? {asyncDelay: new Promise<void>(() => {})} : {}),
  });
}

describe('ProjectSourceMaps', () => {
  beforeEach(() => {
    const {organization, project} = initializeOrg();
    mockWasmSourceMapsRequests({orgSlug: organization.slug, projectSlug: project.slug});
  });

  describe('Artifact Bundles', () => {
    it('renders default state', async () => {
      const {organization, project, routerProps} = initializeOrg({
        router: {
          location: {
            query: {},
            pathname: `/settings/${initializeOrg().organization.slug}/projects/${
              initializeOrg().project.slug
            }/source-maps/`,
          },
        },
      });

      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });

      const mockRequests = renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
      });

      render(<SourceMapsList project={project} {...routerProps} />, {organization});
      expect(mockRequests.artifactBundles).toHaveBeenCalledTimes(1);

      // Search bar
      expect(
        screen.getByPlaceholderText('Filter by Debug ID or Upload ID')
      ).toBeInTheDocument();

      // Artifacts
      expect(await screen.findByText('Upload ID')).toBeInTheDocument();
      expect(
        screen.queryByText(/uploaded as release files are deprecated/)
      ).not.toBeInTheDocument();
      // Release information
      expect(await screen.findByText('Found in Releases')).toBeInTheDocument();
      expect(await screen.findByText(textWithMarkupMatcher('v2.0'))).toBeInTheDocument();
      expect(
        await screen.findByText(textWithMarkupMatcher('2e318148eac9'))
      ).toBeInTheDocument();
      expect(
        await screen.findByText(textWithMarkupMatcher('(Dist: android, iOS)'))
      ).toBeInTheDocument();
      // Date Uploaded
      expect(screen.getByText('Mar 8, 2023 9:53 AM')).toBeInTheDocument();
      expect(screen.getByText('(39 files)')).toBeInTheDocument();

      // Delete button
      expect(screen.getByRole('button', {name: 'Delete Source Maps'})).toBeEnabled();

      renderGlobalModal();

      // Delete item displays a confirmation modal
      await userEvent.click(screen.getByRole('button', {name: 'Delete Source Maps'}));
      expect(
        await screen.findByText('Are you sure you want to delete Source Maps?')
      ).toBeInTheDocument();
      // Close modal
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
      await waitFor(() => {
        expect(mockRequests.artifactBundlesDeletion).toHaveBeenLastCalledWith(
          '/projects/org-slug/project-slug/files/artifact-bundles/',
          expect.objectContaining({
            query: expect.objectContaining({
              bundleId: 'b916a646-2c6b-4e45-af4c-409830a44e0e',
            }),
          })
        );
      });
    });

    it('warns that source maps uploaded as release files are deprecated', async () => {
      const {organization, project, routerProps} = initializeOrg({
        projects: [{platform: 'javascript-react'}],
      });

      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
      });
      renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });

      render(<SourceMapsList project={project} {...routerProps} />, {organization});

      expect(
        await screen.findByText(
          /uploaded as release files are deprecated and will be removed\. Upload/
        )
      ).toBeInTheDocument();
      expect(screen.getByText('sentry sourcemap upload')).toBeInTheDocument();
      expect(
        screen.getByRole('link', {name: 'Read the migration guide'})
      ).toHaveAttribute(
        'href',
        'https://docs.sentry.io/platforms/javascript/guides/react/sourcemaps/troubleshooting_js/migrate-from-release-files/'
      );
    });

    it('shows the removal date from the deprecation header', async () => {
      const {organization, project, routerProps} = initializeOrg();

      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        deprecationDate: '2027-03-01T00:00:00+00:00',
      });
      renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });

      render(<SourceMapsList project={project} {...routerProps} />, {organization});

      expect(
        await screen.findByText(/deprecated and will be removed on/)
      ).toBeInTheDocument();
      expect(screen.getByText('Mar 1, 2027')).toBeInTheDocument();
    });

    it('leaves out the placeholder deprecation date', async () => {
      const {organization, project, routerProps} = initializeOrg();

      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        deprecationDate: '2099-01-01T00:00:00+00:00',
      });
      renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });

      render(<SourceMapsList project={project} {...routerProps} />, {organization});

      expect(
        await screen.findByText(
          /uploaded as release files are deprecated and will be removed\. Upload/
        )
      ).toBeInTheDocument();
      expect(screen.queryByText(/2099/)).not.toBeInTheDocument();
    });

    it('links unsupported project platforms to the JavaScript source maps docs', async () => {
      const {organization, project, routerProps} = initializeOrg({
        project: {platform: 'python'},
      });

      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });
      renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });

      render(<SourceMapsList project={project} {...routerProps} />, {organization});

      expect(await screen.findByRole('link', {name: /read the docs/i})).toHaveAttribute(
        'href',
        'https://docs.sentry.io/platforms/javascript/sourcemaps/'
      );
    });

    it('renders empty state', async () => {
      const {organization, project, routerProps} = initializeOrg({
        router: {
          location: {
            query: {},
            pathname: `/settings/${initializeOrg().organization.slug}/projects/${
              initializeOrg().project.slug
            }/source-maps/artifact-bundles/`,
          },
        },
      });

      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });

      renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });

      render(<SourceMapsList project={project} {...routerProps} />, {organization});

      expect(await screen.findByText('No source maps uploaded')).toBeInTheDocument();
    });

    it('pushes the search and drops the cursor when searching', async () => {
      const {organization, project} = initializeOrg();
      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });
      renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });

      const {router} = render(<SourceMapsList project={project} />, {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/settings/${organization.slug}/projects/${project.slug}/source-maps/`,
            query: {cursor: '0:100:0'},
          },
        },
      });
      const searchBar = screen.getByPlaceholderText('Filter by Debug ID or Upload ID');

      await userEvent.type(searchBar, 'abc{enter}');
      await waitFor(() => expect(router.location.query).toEqual({query: 'abc'}));
      expect(router.historyAction).toBe('PUSH');

      await userEvent.clear(searchBar);
      await userEvent.keyboard('{enter}');
      await waitFor(() => expect(router.location.query).toEqual({query: ''}));
    });
  });

  describe('WebAssembly source maps', () => {
    function renderPage({
      wasmFiles,
      debugFilesRole = 'member',
      projectDebugFilesRole,
      query,
    }: {
      wasmFiles: unknown[];
      debugFilesRole?: string;
      /** A project-level override of the organization's Debug Files Access role. */
      projectDebugFilesRole?: string;
      /** The page's search, as typed into "Filter by Debug ID or Upload ID". */
      query?: string;
    }) {
      const {organization} = initializeOrg({
        organization: {debugFilesRole, orgRole: 'member'},
      });
      const project = DetailedProjectFixture({debugFilesRole: projectDebugFilesRole});
      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });
      renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });
      const wasmRequest = mockWasmSourceMapsRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        body: wasmFiles,
      });
      render(<SourceMapsList project={project} />, {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/settings/${organization.slug}/projects/${project.slug}/source-maps/`,
            query: query ? {query} : {},
          },
        },
      });
      return {organization, project, wasmRequest};
    }

    it('lists the WebAssembly source maps stored as debug files', async () => {
      const sourceMap = DebugFileFixture({
        id: '77',
        objectName: 'app.wasm.map',
        symbolType: 'wasmsourcemap',
        debugId: '128fc9df-bbcc-5bdc-af15-2eba5ced6be8',
      });
      const {organization, project, wasmRequest} = renderPage({wasmFiles: [sourceMap]});

      expect(
        await screen.findByRole('heading', {name: 'WebAssembly Source Maps'})
      ).toBeInTheDocument();
      expect(wasmRequest).toHaveBeenCalled();
      expect(
        screen.getByText('128fc9df-bbcc-5bdc-af15-2eba5ced6be8')
      ).toBeInTheDocument();
      expect(screen.getByText('app.wasm.map')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Download Source Map'})).toHaveAttribute(
        'href',
        `/api/0/projects/${organization.slug}/${project.slug}/files/dsyms/?id=77`
      );
      expect(screen.getByRole('link', {name: 'Debug Files'})).toHaveAttribute(
        'href',
        `/settings/${organization.slug}/projects/${project.slug}/debug-symbols/`
      );
    });

    it('disables the download for users without the debug files role', async () => {
      renderPage({
        wasmFiles: [
          DebugFileFixture({objectName: 'app.wasm.map', symbolType: 'wasmsourcemap'}),
        ],
        debugFilesRole: 'admin',
      });

      const download = await screen.findByRole('button', {name: 'Download Source Map'});
      expect(download).toHaveAttribute('aria-disabled', 'true');
      expect(download).not.toHaveAttribute('href');

      await userEvent.hover(download);
      expect(
        await screen.findByText(/Source maps can only be downloaded by users with/)
      ).toBeInTheDocument();
    });

    it("lets a project's own Debug Files Access role allow the download", async () => {
      renderPage({
        wasmFiles: [
          DebugFileFixture({objectName: 'app.wasm.map', symbolType: 'wasmsourcemap'}),
        ],
        debugFilesRole: 'admin',
        projectDebugFilesRole: 'member',
      });

      const download = await screen.findByRole('button', {name: 'Download Source Map'});
      expect(download).not.toHaveAttribute('aria-disabled', 'true');
      expect(download).toHaveAttribute('href');

      await userEvent.hover(download);
      await expect(
        screen.findByText(/Source maps can only be downloaded by users with/)
      ).rejects.toThrow();
    });

    it('replaces the "no source maps" message when only WebAssembly source maps exist', async () => {
      renderPage({
        wasmFiles: [
          DebugFileFixture({objectName: 'app.wasm.map', symbolType: 'wasmsourcemap'}),
        ],
      });

      expect(
        await screen.findByRole('heading', {name: 'WebAssembly Source Maps'})
      ).toBeInTheDocument();
      expect(screen.queryByText('No source maps uploaded')).not.toBeInTheDocument();
    });

    it('still reports a search without matching uploads', async () => {
      renderPage({
        wasmFiles: [
          DebugFileFixture({objectName: 'app.wasm.map', symbolType: 'wasmsourcemap'}),
        ],
        query: 'abc',
      });

      expect(
        await screen.findByText('No source maps uploads matching your search')
      ).toBeInTheDocument();
    });

    it('shows JS uploads without waiting for WebAssembly source maps', async () => {
      const {organization, project} = initializeOrg();
      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });
      renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
      });
      mockWasmSourceMapsRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        pending: true,
      });

      render(<SourceMapsList project={project} />, {organization});

      expect(await screen.findByText('Upload ID')).toBeInTheDocument();
    });

    it('waits for WebAssembly source maps before saying nothing was uploaded', async () => {
      const {organization, project} = initializeOrg();
      renderReleaseBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });
      const {artifactBundles} = renderDebugIdBundlesMockRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        empty: true,
      });
      mockWasmSourceMapsRequests({
        orgSlug: organization.slug,
        projectSlug: project.slug,
        pending: true,
      });

      render(<SourceMapsList project={project} />, {organization});

      await waitFor(() => expect(artifactBundles).toHaveBeenCalled());
      expect(await screen.findByTestId('loading-indicator')).toBeInTheDocument();
      expect(screen.queryByText('No source maps uploaded')).not.toBeInTheDocument();
    });

    it('shows nothing when the project has no WebAssembly source maps', async () => {
      const {wasmRequest} = renderPage({wasmFiles: []});

      expect(await screen.findByText('No source maps uploaded')).toBeInTheDocument();
      await waitFor(() => expect(wasmRequest).toHaveBeenCalled());
      expect(
        screen.queryByRole('heading', {name: 'WebAssembly Source Maps'})
      ).not.toBeInTheDocument();
    });

    it('ignores other debug files if the server ignores the format filter', async () => {
      const {wasmRequest} = renderPage({
        wasmFiles: [DebugFileFixture({objectName: 'libS.so', symbolType: 'elf'})],
      });

      expect(await screen.findByText('No source maps uploaded')).toBeInTheDocument();
      await waitFor(() => expect(wasmRequest).toHaveBeenCalled());
      expect(
        screen.queryByRole('heading', {name: 'WebAssembly Source Maps'})
      ).not.toBeInTheDocument();
      expect(screen.queryByText('libS.so')).not.toBeInTheDocument();
    });
  });
});
