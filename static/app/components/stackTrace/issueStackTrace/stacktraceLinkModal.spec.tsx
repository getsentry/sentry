import {GitHubIntegrationFixture} from 'sentry-fixture/githubIntegration';
import {BitbucketIntegrationConfigFixture} from 'sentry-fixture/integrationListDirectory';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {RepositoryFixture} from 'sentry-fixture/repository';
import {RepositoryProjectPathConfigFixture} from 'sentry-fixture/repositoryProjectPathConfig';

import {act, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {openModal} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import * as analytics from 'sentry/utils/analytics';

import {StacktraceLinkModal} from './stacktraceLinkModal';

jest.mock('sentry/utils/analytics');

describe('StacktraceLinkModal', () => {
  const org = OrganizationFixture();
  const project = ProjectFixture();
  const integration = GitHubIntegrationFixture();
  const filename = '/sentry/app.py';
  const repo = RepositoryFixture({integrationId: integration.id});
  const config = RepositoryProjectPathConfigFixture({project, repo, integration});
  const sourceUrl = 'https://github.com/getsentry/sentry/blob/master/src/sentry/app.py';
  const configData = {
    stackRoot: '',
    sourceRoot: 'src/',
    integrationId: integration.id,
    repositoryId: repo.id,
    defaultBranch: 'master',
    provider: 'github',
  };
  const onSubmit = jest.fn();
  const closeModal = jest.fn();
  const analyticsSpy = jest.spyOn(analytics, 'trackAnalytics');

  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/code-mappings/`,
      method: 'POST',
    });
    MockApiClient.addMockResponse({
      url: `/projects/${org.slug}/${project.slug}/stacktrace-link/`,
      body: {config, sourceUrl, integrations: [integration]},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/derive-code-mappings/`,
      body: [],
    });
  });
  afterEach(() => {
    act(() => void toast.dismiss());
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  it('links to source code with one GitHub integration', () => {
    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename={filename}
          closeModal={closeModal}
          integrations={[integration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    expect(screen.getByText('Set up Code Mapping')).toBeInTheDocument();

    // Links to GitHub with one integration
    expect(
      screen.getByRole('link', {name: 'Open Test Integration on GitHub'})
    ).toHaveAttribute('href', 'https://github.com/test-integration');
    expect(
      screen.getByText(
        'We couldn’t find the source file automatically. Paste its GitHub URL so we can link to the source and identify suspect commits.'
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText('Find the repository containing this file')
    ).toBeInTheDocument();
    expect(screen.getByText('Paste the file URL')).toBeInTheDocument();
  });

  it('shows a copyable long filename', () => {
    const longFilename = String.raw`C:\home\site\repository\backend\src\Fulfillment.Tresis\code\Services\BalanceCheckService.cs`;

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename={longFilename}
          closeModal={closeModal}
          integrations={[integration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    expect(screen.getByRole('textbox', {name: 'File path'})).toHaveValue(longFilename);
    expect(screen.getByRole('button', {name: 'Copy to clipboard'})).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'File URL'})).not.toHaveAttribute(
      'placeholder',
      expect.stringContaining(longFilename)
    );
  });

  it.each(['', 'not-a-url'])('rejects an invalid file URL: %p', async value => {
    const parsingRequest = MockApiClient.addMockResponse({
      url: `/projects/${org.slug}/${project.slug}/repo-path-parsing/`,
      method: 'POST',
      body: configData,
    });

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename={filename}
          closeModal={closeModal}
          integrations={[integration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    if (value) {
      await userEvent.type(screen.getByRole('textbox', {name: 'File URL'}), value);
    }
    await userEvent.click(screen.getByRole('button', {name: 'Save mapping'}));

    expect(await screen.findByText('Enter a valid URL')).toBeInTheDocument();
    expect(parsingRequest).not.toHaveBeenCalled();
    expect(closeModal).not.toHaveBeenCalled();
  });

  it('closes modal after successful quick setup', async () => {
    const parsingRequest = MockApiClient.addMockResponse({
      url: `/projects/${org.slug}/${project.slug}/repo-path-parsing/`,
      method: 'POST',
      body: {...configData},
    });
    const codeMappingRequest = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/code-mappings/`,
      method: 'POST',
    });

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename={filename}
          closeModal={closeModal}
          integrations={[integration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    await userEvent.type(screen.getByRole('textbox', {name: 'File URL'}), sourceUrl);
    await userEvent.click(screen.getByRole('button', {name: 'Save mapping'}));
    await waitFor(() => {
      expect(closeModal).toHaveBeenCalled();
    });
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(parsingRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({data: {sourceUrl, stackPath: filename}})
    );
    expect(codeMappingRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({data: {...configData, projectId: project.id}})
    );
  });

  it('keeps modal open on unsuccessful quick setup', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${org.slug}/${project.slug}/repo-path-parsing/`,
      method: 'POST',
      body: {sourceUrl: ['Could not find repo']},
      statusCode: 400,
    });

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename={filename}
          closeModal={closeModal}
          integrations={[integration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    await userEvent.type(screen.getByRole('textbox', {name: 'File URL'}), sourceUrl);
    await userEvent.click(screen.getByRole('button', {name: 'Save mapping'}));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'We can’t access this repository.'
    );
    expect(closeModal).not.toHaveBeenCalled();
    expect(screen.getByRole('link', {name: 'Add it'})).toHaveAttribute(
      'href',
      '/settings/org-slug/repos/'
    );
  });

  it('shows the detail message when the mapping cannot be derived', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${org.slug}/${project.slug}/repo-path-parsing/`,
      method: 'POST',
      body: {detail: 'Could not determine code mapping from provided paths'},
      statusCode: 400,
    });

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename={filename}
          closeModal={closeModal}
          integrations={[integration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    await userEvent.type(screen.getByRole('textbox', {name: 'File URL'}), sourceUrl);
    await userEvent.click(screen.getByRole('button', {name: 'Save mapping'}));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not determine code mapping from provided paths'
    );
    expect(closeModal).not.toHaveBeenCalled();
  });

  it('displays suggestions from code mappings', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/derive-code-mappings/`,
      body: [
        {
          filename: 'stack/root/file/stack/root/file/stack/root/file.py',
          repo_name: 'getsentry/codemap',
          repo_branch: 'master',
          stacktrace_root: '/stack/root',
          source_path: '/source/root/',
        },
        {
          filename: 'stack/root/file.py',
          repo_name: 'getsentry/codemap',
          repo_branch: 'master',
          stacktrace_root: '/stack/root',
          source_path: '/source/root/',
        },
      ],
    });
    MockApiClient.addMockResponse({
      url: `/projects/${org.slug}/${project.slug}/repo-path-parsing/`,
      method: 'POST',
      body: {...configData},
    });

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename={filename}
          closeModal={closeModal}
          integrations={[integration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    expect(
      await screen.findByText('Copy a suggested URL or paste the file URL')
    ).toBeInTheDocument();
    const suggestion =
      'https://github.com/getsentry/codemap/blob/master/stack/root/file.py';
    expect(screen.getByDisplayValue(suggestion)).toBeInTheDocument();

    // Paste and save suggestion
    await userEvent.type(screen.getByRole('textbox', {name: 'File URL'}), suggestion);
    await userEvent.click(screen.getByRole('button', {name: 'Save mapping'}));
    await waitFor(() => {
      expect(closeModal).toHaveBeenCalled();
    });

    expect(analyticsSpy).toHaveBeenCalledWith(
      'integrations.stacktrace_complete_setup',
      expect.objectContaining({is_suggestion: true, provider: 'github'})
    );
  });

  it('displays nothing for null body', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/derive-code-mappings/`,
      body: {},
    });

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename={filename}
          closeModal={closeModal}
          integrations={[integration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    // Wait for component to render, then check that suggestions text is not present
    await waitFor(() => {
      expect(
        screen.queryByText('Copy a suggested URL or paste the file URL')
      ).not.toBeInTheDocument();
    });
  });

  it('shows code path configuration options specific to Bitbucket', () => {
    const bitbucketIntegration = BitbucketIntegrationConfigFixture();
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/derive-code-mappings/`,
      body: [],
    });

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename="app/app.py"
          closeModal={closeModal}
          integrations={[bitbucketIntegration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    expect(screen.getByText('Set up Code Mapping')).toBeInTheDocument();
    expect(
      screen.getByRole('link', {
        name: 'Open {fb715533-bbd7-4666-aa57-01dc93dd9cc0} on Bitbucket',
      })
    ).toBeInTheDocument();

    const textInput = screen.getByRole('textbox', {name: 'File URL'});
    expect(textInput).toHaveAttribute(
      'placeholder',
      'https://bitbucket.org/workspace/repository/src/main/path/to/file'
    );
  });

  it('uses GitHub URL format when multiple providers are present', () => {
    const bitbucketIntegration = BitbucketIntegrationConfigFixture();
    const githubIntegration = GitHubIntegrationFixture();

    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/derive-code-mappings/`,
      body: [
        {
          filename: 'app/app.py',
          repo_name: 'shashank-jarmale/test-sentry/test-python-bitbucket',
          repo_branch: 'main',
          stacktrace_root: '/app',
          source_path: '/app/',
        },
      ],
    });

    renderGlobalModal();
    act(() =>
      openModal(modalProps => (
        <StacktraceLinkModal
          {...modalProps}
          filename="app/app.py"
          closeModal={closeModal}
          integrations={[bitbucketIntegration, githubIntegration]}
          organization={org}
          project={project}
          onSubmit={onSubmit}
        />
      ))
    );

    expect(screen.getByText('Set up Code Mapping')).toBeInTheDocument();
    expect(screen.queryByText('Bitbucket')).not.toBeInTheDocument();
    expect(screen.queryByText('GitHub')).not.toBeInTheDocument();
    expect(screen.getByText('Open your source code provider')).toBeInTheDocument();
    expect(
      screen.getByText(
        'We couldn’t find the source file automatically. Paste its URL so we can link to the source and identify suspect commits.'
      )
    ).toBeInTheDocument();

    expect(
      screen.queryByText(
        'https://github.com/shashank-jarmale/test-sentry/test-python-bitbucket/blob/main/app/app.py'
      )
    ).not.toBeInTheDocument();

    const textInput = screen.getByRole('textbox', {name: 'File URL'});
    expect(textInput).toHaveAttribute(
      'placeholder',
      'https://github.com/organization/repository/blob/main/path/to/file'
    );
  });
});
