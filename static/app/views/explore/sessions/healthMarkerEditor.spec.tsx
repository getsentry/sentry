import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {makeClosableHeader, type ModalRenderProps} from '@sentry/scraps/modal';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {DEFAULT_HEALTH_MARKERS, markerCountField, markerRateField} from './api';
import {HealthMarkerEditor} from './healthMarkerEditor';
import type {HealthMarker} from './types';

const organization = OrganizationFixture({features: ['sessions-v2']});
const base = `/organizations/${organization.slug}`;
const stubEl = (props: {children?: React.ReactNode}) => <div>{props.children}</div>;

const SAVED: HealthMarker = {
  id: '11',
  name: 'Checkout failed',
  query: 'flags.new_checkout:true',
  kind: 'session',
  projectId: null,
  isDefault: false,
  createdBy: null,
  dateCreated: '2026-12-21T00:00:00Z',
};

function renderEditor(marker?: HealthMarker) {
  const closeModal = jest.fn();
  render(
    <HealthMarkerEditor
      Header={makeClosableHeader(closeModal)}
      Body={stubEl as ModalRenderProps['Body']}
      Footer={stubEl as ModalRenderProps['Footer']}
      closeModal={closeModal}
      marker={marker}
    />,
    {organization}
  );
  return {closeModal};
}

describe('HealthMarkerEditor', () => {
  beforeEach(() => {
    localStorage.clear();
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '24h', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: `${base}/trace-items/attributes/`, body: []});
    MockApiClient.addMockResponse({url: `${base}/recent-searches/`, body: []});
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: [SAVED],
    });
    MockApiClient.addMockResponse({
      url: `${base}/events/`,
      body: {
        data: [
          {[markerCountField(SAVED.query)]: 42, [markerRateField(SAVED.query)]: 0.125},
        ],
      },
    });
  });

  it('previews how many sessions the query matches', async () => {
    renderEditor(SAVED);
    expect(
      await screen.findByText('42 sessions (12.5%) match in the selected period.')
    ).toBeInTheDocument();
  });

  it('saves an edited marker through the markers API', async () => {
    const update = MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/11/`,
      method: 'PUT',
      body: {...SAVED, name: 'Checkout broken'},
    });
    const {closeModal} = renderEditor(SAVED);

    const name = screen.getByLabelText('Name');
    await userEvent.clear(name);
    await userEvent.type(name, 'Checkout broken');
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => expect(closeModal).toHaveBeenCalled());
    expect(update).toHaveBeenCalledWith(
      `${base}/sessions-v2/health-markers/11/`,
      expect.objectContaining({
        data: {
          name: 'Checkout broken',
          query: 'flags.new_checkout:true',
          kind: 'session',
          projectId: null,
        },
      })
    );
  });

  it('reports a saved marker that is gone', async () => {
    const update = MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/11/`,
      method: 'PUT',
      statusCode: 404,
      body: {detail: 'Not found'},
    });
    const {closeModal} = renderEditor(SAVED);

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => expect(update).toHaveBeenCalled());
    expect(closeModal).not.toHaveBeenCalled();
  });

  it('deletes a saved marker', async () => {
    const remove = MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/11/`,
      method: 'DELETE',
    });
    const {closeModal} = renderEditor(SAVED);

    await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

    await waitFor(() => expect(closeModal).toHaveBeenCalled());
    expect(remove).toHaveBeenCalled();
  });

  it('does not let a platform default be changed or deleted', async () => {
    renderEditor(DEFAULT_HEALTH_MARKERS[0]);
    expect(await screen.findByTestId('health-marker-preview')).toBeInTheDocument();

    expect(screen.getByRole('button', {name: 'Save Changes'})).toBeDisabled();
    expect(screen.queryByRole('button', {name: 'Delete'})).not.toBeInTheDocument();
  });

  it('needs a name and a query to add a marker', async () => {
    renderEditor();

    expect(screen.getByRole('button', {name: 'Add Marker'})).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Name'), 'Crashed on Linux');
    expect(screen.getByRole('button', {name: 'Add Marker'})).toBeDisabled();
  });
});

describe('HealthMarkerEditor alerts', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '24h', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: `${base}/trace-items/attributes/`, body: []});
    MockApiClient.addMockResponse({url: `${base}/recent-searches/`, body: []});
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: [SAVED],
    });
    MockApiClient.addMockResponse({url: `${base}/events/`, body: {data: []}});
  });

  it('opens a session health monitor on the marker', async () => {
    const {closeModal} = renderEditor(SAVED);
    const link = await screen.findByRole('button', {name: 'Create Alert'});
    const url = new URL(link.getAttribute('href')!, 'http://localhost');
    expect(url.pathname).toBe(
      `/organizations/${organization.slug}/monitors/new/settings/`
    );
    expect(url.searchParams.get('detectorType')).toBe('session_health');
    expect(JSON.parse(url.searchParams.get('draft')!)).toEqual({
      metric: 'marker_rate',
      markerId: '11',
      name: 'Checkout failed',
    });
    await userEvent.click(link);
    expect(closeModal).toHaveBeenCalled();
  });

  it('alerts on a classifier marker’s classifier rate', async () => {
    renderEditor({
      ...SAVED,
      id: 'classifier:user_frustrated',
      name: 'User frustrated',
      isDefault: true,
      source: 'classifier',
    });
    const link = await screen.findByRole('button', {name: 'Create Alert'});
    const url = new URL(link.getAttribute('href')!, 'http://localhost');
    expect(JSON.parse(url.searchParams.get('draft')!)).toEqual({
      metric: 'classifier_rate',
      classifier: 'user_frustrated',
      name: 'User frustrated',
    });
  });

  it('has no alert for a marker that isn’t saved yet', async () => {
    renderEditor();
    expect(await screen.findByText('Add Health Marker')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole('button', {name: 'Create Alert'})).not.toBeInTheDocument()
    );
  });
});
