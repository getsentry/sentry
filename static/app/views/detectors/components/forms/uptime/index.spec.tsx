import {UptimeDetectorFixture} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {PreviewCheckStatus} from 'sentry/views/detectors/components/uptime/types';
import DetectorEdit from 'sentry/views/detectors/edit';

it('omits the hidden body during a test and preserves it when saving', async () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture({environments: ['production']});
  OrganizationStore.init();
  OrganizationStore.onUpdate(organization, {replace: true});
  ProjectsStore.loadInitialData([project]);
  MockApiClient.clearMockResponses();

  for (const resource of [
    'members',
    'teams',
    'workflows',
    'monitors-schedule-window',
    'monitors-schedule-buckets',
  ]) {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/${resource}/`,
      body: [],
    });
  }

  const detector = UptimeDetectorFixture({projectId: project.id});
  detector.dataSources[0].queryObj.method = 'POST';
  detector.dataSources[0].queryObj.body = '{"example": true}';

  const detectorPath = `/organizations/${organization.slug}/detectors/${detector.id}/`;
  MockApiClient.addMockResponse({url: detectorPath, body: detector});
  const saveDetector = MockApiClient.addMockResponse({
    url: detectorPath,
    method: 'PUT',
    body: detector,
  });
  const previewPath = `/organizations/${organization.slug}/uptime-preview-check/`;
  const preview = MockApiClient.addMockResponse({
    url: previewPath,
    method: 'POST',
    body: {check_result: {status: PreviewCheckStatus.SUCCESS}},
  });

  render(<DetectorEdit />, {
    organization,
    initialRouterConfig: {
      route: '/organizations/:orgId/monitors/:detectorId/edit/',
      location: {
        pathname: `/organizations/${organization.slug}/monitors/${detector.id}/edit/`,
      },
    },
  });

  expect(await screen.findByRole('textbox', {name: 'Body'})).toHaveValue(
    '{"example": true}'
  );
  await selectEvent.select(screen.getByRole('combobox', {name: 'Method'}), 'GET');
  expect(screen.queryByRole('textbox', {name: 'Body'})).not.toBeInTheDocument();

  const url = screen.getByRole('textbox', {name: 'URL'});
  await userEvent.clear(url);
  await userEvent.click(url);
  await userEvent.paste('https://updated.example.com');

  const requestData = {
    assertion: null,
    body: null,
    headers: [],
    method: 'GET',
    timeoutMs: 5000,
    url: 'https://updated.example.com',
  };

  await userEvent.click(screen.getByRole('button', {name: 'Test Monitor'}));

  await waitFor(() => {
    expect(preview).toHaveBeenCalledWith(
      previewPath,
      expect.objectContaining({data: requestData})
    );
  });
  expect(saveDetector).not.toHaveBeenCalled();

  await userEvent.click(screen.getByRole('button', {name: 'Save'}));

  await waitFor(() => {
    expect(saveDetector).toHaveBeenCalledWith(
      detectorPath,
      expect.objectContaining({
        data: expect.objectContaining({
          dataSources: [
            expect.objectContaining({...requestData, body: '{"example": true}'}),
          ],
        }),
      })
    );
  });
});
