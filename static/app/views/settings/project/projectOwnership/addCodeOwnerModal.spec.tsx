import {GitHubIntegrationFixture} from 'sentry-fixture/githubIntegration';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {RepositoryFixture} from 'sentry-fixture/repository';
import {RepositoryProjectPathConfigFixture} from 'sentry-fixture/repositoryProjectPathConfig';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {
  makeClosableHeader,
  makeCloseButton,
  ModalBody,
  ModalFooter,
  ModalTitle,
} from '@sentry/scraps/modal';

import {AddCodeOwnerModal} from './addCodeOwnerModal';

describe('AddCodeOwnerModal', () => {
  const org = OrganizationFixture({features: ['integrations-codeowners']});
  const project = ProjectFixture();
  const integration = GitHubIntegrationFixture();
  const repo = RepositoryFixture({
    integrationId: integration.id,
    id: '5',
    name: 'example/hello-there',
  });

  const codeMapping = RepositoryProjectPathConfigFixture({
    project,
    repo,
    integration,
    stackRoot: 'stack/root',
    sourceRoot: 'source/root',
  });

  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/code-mappings/`,
      method: 'GET',
      body: [codeMapping],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/integrations/`,
      method: 'GET',
      body: [integration],
    });
  });

  it('renders', async () => {
    render(
      <AddCodeOwnerModal
        Body={ModalBody}
        closeModal={jest.fn()}
        CloseButton={makeCloseButton(jest.fn())}
        Header={makeClosableHeader(jest.fn())}
        Title={ModalTitle}
        Footer={ModalFooter}
        organization={org}
        project={project}
      />
    );
    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Add File'})).toBeDisabled()
    );
  });

  it('renders codeowner file', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/code-mappings/${codeMapping.id}/codeowners/`,
      method: 'GET',
      body: {html_url: 'blah', filepath: 'CODEOWNERS', raw: '* @MeredithAnya\n'},
    });

    render(
      <AddCodeOwnerModal
        Body={ModalBody}
        closeModal={jest.fn()}
        CloseButton={makeCloseButton(jest.fn())}
        Header={makeClosableHeader(jest.fn())}
        Title={ModalTitle}
        Footer={ModalFooter}
        organization={org}
        project={project}
      />
    );

    await userEvent.click(await screen.findByRole('combobox'));
    await userEvent.click(
      await screen.findByRole('option', {
        name: `Repo Name: ${codeMapping.repoName}, Stack Trace Root: ${codeMapping.stackRoot}, Source Code Root: ${codeMapping.sourceRoot}`,
      })
    );

    expect(await screen.findByTestId('icon-check-mark')).toBeInTheDocument();

    expect(screen.getByRole('button', {name: 'Preview File'})).toHaveAttribute(
      'href',
      'blah'
    );
  });

  it('renders no codeowner file found', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/code-mappings/${codeMapping.id}/codeowners/`,
      method: 'GET',
      statusCode: 200,
    });

    render(
      <AddCodeOwnerModal
        Body={ModalBody}
        closeModal={jest.fn()}
        CloseButton={makeCloseButton(jest.fn())}
        Header={makeClosableHeader(jest.fn())}
        Title={ModalTitle}
        Footer={ModalFooter}
        organization={org}
        project={project}
      />
    );

    await userEvent.click(await screen.findByRole('combobox'));
    await userEvent.click(
      await screen.findByRole('option', {
        name: `Repo Name: ${codeMapping.repoName}, Stack Trace Root: ${codeMapping.stackRoot}, Source Code Root: ${codeMapping.sourceRoot}`,
      })
    );

    expect(screen.getByText('No codeowner file found.')).toBeInTheDocument();
  });

  it('adds codeowner file', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/code-mappings/${codeMapping.id}/codeowners/`,
      method: 'GET',
      body: {html_url: 'blah', filepath: 'CODEOWNERS', raw: '* @MeredithAnya\n'},
    });

    const addFileRequest = MockApiClient.addMockResponse({
      url: `/projects/${org.slug}/${project.slug}/codeowners/`,
      method: 'POST',
      body: {},
    });

    const handleCloseModal = jest.fn();

    render(
      <AddCodeOwnerModal
        Body={ModalBody}
        closeModal={handleCloseModal}
        CloseButton={makeCloseButton(jest.fn())}
        Header={makeClosableHeader(jest.fn())}
        Title={ModalTitle}
        Footer={ModalFooter}
        organization={org}
        project={project}
      />
    );

    await userEvent.click(await screen.findByRole('combobox'));
    await userEvent.click(
      await screen.findByRole('option', {
        name: `Repo Name: ${codeMapping.repoName}, Stack Trace Root: ${codeMapping.stackRoot}, Source Code Root: ${codeMapping.sourceRoot}`,
      })
    );

    await waitFor(() => {
      expect(screen.getByRole('button', {name: 'Add File'})).toBeEnabled();
    });
    await userEvent.click(screen.getByRole('button', {name: 'Add File'}));

    await waitFor(() => {
      expect(addFileRequest).toHaveBeenCalledWith(
        `/projects/${org.slug}/${project.slug}/codeowners/`,
        expect.objectContaining({data: {codeMappingId: '2', raw: '* @MeredithAnya\n'}})
      );
    });

    expect(handleCloseModal).toHaveBeenCalled();
  });

  describe('without code mappings', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/code-mappings/`,
        method: 'GET',
        body: [],
      });
    });

    it('shows Connected Repositories link when an integration exists', async () => {
      render(
        <AddCodeOwnerModal
          Body={ModalBody}
          closeModal={jest.fn()}
          CloseButton={makeCloseButton(jest.fn())}
          Header={makeClosableHeader(jest.fn())}
          Title={ModalTitle}
          Footer={ModalFooter}
          organization={org}
          project={project}
        />
      );

      const link = await screen.findByRole('button', {
        name: 'Go to Connected Repositories',
      });
      expect(link).toHaveAttribute(
        'href',
        `/settings/${org.slug}/projects/${project.slug}/`
      );
    });

    it('shows install integration fallback when no integrations exist', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/integrations/`,
        method: 'GET',
        body: [],
      });

      render(
        <AddCodeOwnerModal
          Body={ModalBody}
          closeModal={jest.fn()}
          CloseButton={makeCloseButton(jest.fn())}
          Header={makeClosableHeader(jest.fn())}
          Title={ModalTitle}
          Footer={ModalFooter}
          organization={org}
          project={project}
        />
      );

      expect(
        await screen.findByText(
          'Install a GitHub or GitLab integration to use this feature.'
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Setup Integration'})).toHaveAttribute(
        'href',
        `/settings/${org.slug}/integrations/`
      );
    });
  });
});
