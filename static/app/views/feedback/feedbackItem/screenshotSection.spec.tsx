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
} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import {ScreenshotSection} from './screenshotSection';

describe('ScreenshotSection', () => {
  const organization = OrganizationFixture({features: ['event-attachments']});
  const project = ProjectFixture();
  const event = EventFixture();
  const url = `/projects/${organization.slug}/${project.slug}/events/${event.id}/attachments/`;
  const cart = EventAttachmentFixture({event_id: event.id, id: '1', name: 'cart.png'});
  const phone = EventAttachmentFixture({event_id: event.id, id: '2', name: 'phone.png'});

  function renderScreenshots() {
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({url, body: [cart, phone]});
    render(
      <ScreenshotSection
        event={event}
        organization={organization}
        projectSlug={project.slug}
      />,
      {organization}
    );
    renderGlobalModal();
  }

  it('can retry a preview that fails to load', async () => {
    renderScreenshots();
    const [preview] = await screen.findAllByTestId('image-viewer');
    fireEvent.error(preview!);
    expect(screen.getByText('Preview unavailable')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
    expect(screen.queryByText('Preview unavailable')).not.toBeInTheDocument();
  });

  it('deletes a screenshot after confirming', async () => {
    const deleteRequest = MockApiClient.addMockResponse({
      url: `${url}${phone.id}/`,
      method: 'DELETE',
    });
    renderScreenshots();
    await userEvent.click(
      await screen.findByRole('button', {name: 'Actions for phone.png'})
    );
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Delete screenshot'})
    );
    expect(deleteRequest).not.toHaveBeenCalled();

    await userEvent.click(await screen.findByRole('button', {name: 'Delete screenshot'}));
    expect(deleteRequest).toHaveBeenCalledTimes(1);
  });

  it('navigates between screenshots with the arrow keys', async () => {
    renderScreenshots();
    const [preview] = await screen.findAllByTestId('image-viewer');
    fireEvent.load(preview!);
    await userEvent.click(screen.getByRole('button', {name: 'Open screenshot cart.png'}));
    expect(await screen.findByRole('heading', {name: 'cart.png'})).toBeInTheDocument();

    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('heading', {name: 'phone.png'})).toBeInTheDocument();
  });
});
