import {EventFixture} from 'sentry-fixture/event';
import {EntryDebugMetaFixture} from 'sentry-fixture/eventEntry';
import {ImageFixture} from 'sentry-fixture/image';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {act, screen, waitFor} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {openModal} from '@sentry/scraps/modal';

import {DebugImageDetails} from 'sentry/components/events/interfaces/debugMeta/debugImageDetails';
import {ImageStatus} from 'sentry/types/debugImage';

describe('Debug Meta - Image Details', () => {
  const image = ImageFixture();
  const eventEntryDebugMeta = EntryDebugMetaFixture({data: {images: [image]}});
  const event = EventFixture({entries: [eventEntryDebugMeta]});
  const {organization, project} = initializeOrg();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/files/dsyms/`,
      method: 'GET',
      body: [],
      match: [
        MockApiClient.matchQuery({debug_id: image?.debug_id, code_id: image?.code_id}),
      ],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/builtin-symbol-sources/`,
      method: 'GET',
      body: [],
    });
  });

  it('Candidates correctly sorted', async () => {
    renderGlobalModal();

    act(() =>
      openModal(modalProps => (
        <DebugImageDetails
          {...modalProps}
          organization={organization}
          image={{...image, status: ImageStatus.FOUND}}
          projSlug={project.slug}
          event={event}
          onReprocessEvent={jest.fn()}
        />
      ))
    );

    await waitFor(() =>
      expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument()
    );

    // Check status order.
    // The UI shall sort the candidates by status. However, this sorting is not alphabetical but in the following order:
    // Permissions -> Failed -> Ok -> Deleted (previous Ok) -> Unapplied -> Not Found
    const statusColumns = screen
      .getAllByTestId('status')
      .map(statusColumn => statusColumn.textContent);
    expect(statusColumns).toEqual(['Malformed', 'Malformed', 'Failed', 'Deleted']);

    // const informationColumn = candidates.find('InformationColumn');

    // Check source names order.
    // The UI shall sort the candidates by source name (alphabetical within each status group)
    const sourceNames = screen
      .getAllByTestId('source-name')
      .map(sourceName => sourceName.textContent);
    expect(sourceNames).toEqual(['Austria', 'Belgium', 'America', 'Sentry']);

    // Check location order.
    // The UI shall sort the candidates by source location (alphabetical within each status group)
    const locations = screen
      .getAllByTestId('filename-or-location')
      .map(location => location.textContent);
    // Only 3 results are returned, as the UI only displays the Location component
    // when the location is defined and when it is not internal
    expect(locations).toEqual(['burgenland', 'brussels', 'arizona']);
  });
});
