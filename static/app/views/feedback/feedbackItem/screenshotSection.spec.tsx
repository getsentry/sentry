import {EventFixture} from 'sentry-fixture/event';
import {EventAttachmentFixture} from 'sentry-fixture/eventAttachment';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  fireEvent,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import {ScreenshotSection} from './screenshotSection';

describe('ScreenshotSection', () => {
  const organization = OrganizationFixture({
    features: ['event-attachments'],
    access: ['attachment:read'],
  });
  const project = ProjectFixture({access: []});
  const event = EventFixture();
  const props = {organization, projectSlug: project.slug, event};
  const url = `/projects/${organization.slug}/${project.slug}/events/${event.id}/attachments/`;
  const first = EventAttachmentFixture({
    event_id: event.id,
    name: 'cart.png',
    mimetype: 'application/octet-stream',
  });
  const second = EventAttachmentFixture({event_id: event.id, id: '2', name: 'phone.png'});

  beforeEach(() => {
    ProjectsStore.loadInitialData([project]);
  });

  it('retries a failed attachment request', async () => {
    MockApiClient.addMockResponse({url, statusCode: 500});
    render(<ScreenshotSection {...props} />, {organization});
    expect(await screen.findByText('Could not load attachments')).toBeVisible();
    MockApiClient.addMockResponse({url, body: [first]});
    await userEvent.click(screen.getByRole('button', {name: 'Try again'}));
    expect(await screen.findByText('Loading preview…')).toBeVisible();
  });

  it('offers download and retry instead of opening a broken image', async () => {
    MockApiClient.addMockResponse({url, body: [first]});
    render(<ScreenshotSection {...props} />, {organization});
    const open = await screen.findByRole('button', {name: 'Open screenshot cart.png'});
    expect(open).toBeDisabled();
    fireEvent.error(within(open).getByRole('img'));
    expect(screen.getByText('Preview unavailable')).toBeVisible();
    expect(screen.getByText('cart.png')).toBeVisible();
    expect(screen.getByRole('button', {name: 'Download'})).toHaveAttribute(
      'href',
      expect.stringContaining(`${url}${first.id}/?download=1`)
    );
    expect(open).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
    fireEvent.load(screen.getByTestId('image-viewer'));
    expect(screen.getByRole('button', {name: 'Open screenshot cart.png'})).toBeEnabled();
    expect(screen.queryByText('Loading preview…')).not.toBeInTheDocument();
  });

  it('keeps downloads available without write access', async () => {
    MockApiClient.addMockResponse({url, body: [first]});
    render(<ScreenshotSection {...props} />, {organization});
    await userEvent.click(
      await screen.findByRole('button', {name: 'Actions for cart.png'})
    );
    expect(await screen.findByRole('menuitemradio', {name: 'Download'})).toBeVisible();
    expect(screen.queryByText('Delete screenshot')).not.toBeInTheDocument();
  });

  it('confirms deletion of only the selected attachment', async () => {
    ProjectsStore.loadInitialData([{...project, access: ['attachment:write']}]);
    MockApiClient.addMockResponse({url, body: [first, second]});
    const remove = MockApiClient.addMockResponse({
      url: `${url}${second.id}/`,
      method: 'DELETE',
    });
    render(<ScreenshotSection {...props} />, {organization});
    renderGlobalModal();
    await userEvent.click(
      await screen.findByRole('button', {name: 'Actions for phone.png'})
    );
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Delete screenshot'})
    );
    expect(remove).not.toHaveBeenCalled();
    await userEvent.click(await screen.findByRole('button', {name: 'Delete screenshot'}));
    expect(remove).toHaveBeenCalledTimes(1);
    expect(
      screen.getByRole('button', {name: 'Actions for cart.png'})
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Actions for phone.png'})
    ).not.toBeInTheDocument();
  });

  it('wraps around and resets zoom and errors when navigating the viewer', async () => {
    MockApiClient.addMockResponse({url, body: [first, second]});
    render(<ScreenshotSection {...props} />, {organization});
    renderGlobalModal();
    const open = await screen.findByRole('button', {name: 'Open screenshot cart.png'});
    fireEvent.load(within(open).getByRole('img'));
    await userEvent.click(open);
    const modal = within(await screen.findByRole('dialog'));
    const preview = modal.getByTestId('image-viewer');
    Object.defineProperty(preview, 'naturalWidth', {value: 1200});
    fireEvent.load(preview);
    await userEvent.click(modal.getByRole('button', {name: 'View actual size'}));
    expect(modal.getByRole('button', {name: 'Fit to window'})).toBeEnabled();
    // Arrow keys pan the zoomed image instead of leaving it.
    await userEvent.keyboard('{ArrowLeft}');
    expect(modal.getByText('1 of 2')).toBeVisible();
    await userEvent.click(modal.getByRole('button', {name: 'Fit to window'}));
    await userEvent.keyboard('{ArrowLeft}');
    expect(modal.getByRole('heading', {name: 'phone.png'})).toBeVisible();
    expect(modal.getByText('2 of 2')).toBeVisible();
    expect(modal.getByRole('button', {name: 'Download screenshot'})).toHaveAttribute(
      'href',
      expect.stringContaining(`${url}${second.id}/?download=1`)
    );
    fireEvent.error(modal.getByTestId('image-viewer'));
    expect(modal.getByText('Preview unavailable')).toBeVisible();
    await userEvent.click(modal.getByRole('button', {name: 'Next'}));
    expect(modal.getByText('1 of 2')).toBeVisible();
    const reloaded = modal.getByTestId('image-viewer');
    Object.defineProperty(reloaded, 'naturalWidth', {value: 1200});
    fireEvent.load(reloaded);
    expect(modal.getByRole('button', {name: 'View actual size'})).toBeEnabled();
  });
});
