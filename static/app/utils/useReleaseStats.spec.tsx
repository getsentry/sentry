import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useReleaseStats} from './useReleaseStats';

const organization = OrganizationFixture();
const url = `/organizations/${organization.slug}/releases/stats/`;

describe('useReleaseStats', () => {
  it('requests a relative period as an explicit start and end', async () => {
    const request = MockApiClient.addMockResponse({url, body: []});

    renderHookWithProviders(
      () =>
        useReleaseStats({
          datetime: {period: '14d', start: null, end: null, utc: null},
          environments: [],
          projects: [1],
        }),
      {organization}
    );

    // The mocked current time is 2017-10-17T02:41:20Z
    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        url,
        expect.objectContaining({
          query: {
            environment: [],
            project: [1],
            start: '2017-10-03T02:42:00',
            end: '2017-10-17T02:42:00',
          },
        })
      )
    );
  });

  it('requests an absolute range as given', async () => {
    const request = MockApiClient.addMockResponse({url, body: []});

    renderHookWithProviders(
      () =>
        useReleaseStats({
          datetime: {
            period: null,
            start: '2017-09-01T00:00:00',
            end: '2017-09-30T00:00:00',
            utc: true,
          },
          environments: [],
          projects: [1],
        }),
      {organization}
    );

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        url,
        expect.objectContaining({
          query: {
            environment: [],
            project: [1],
            start: '2017-09-01T00:00:00.000',
            end: '2017-09-30T00:00:00.000',
            utc: 'true',
          },
        })
      )
    );
  });

  it('requests releases matching a query when provided a query', async () => {
    const request = MockApiClient.addMockResponse({url, body: []});

    renderHookWithProviders(
      () =>
        useReleaseStats({
          datetime: {period: '14d', start: null, end: null, utc: null},
          environments: [],
          projects: [1],
          query: 'release:1.0.0',
        }),
      {organization}
    );

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        url,
        expect.objectContaining({
          query: expect.objectContaining({query: 'release:1.0.0'}),
        })
      )
    );
  });

  it('fetches every page of releases', async () => {
    const pageCount = 12;
    for (let page = 0; page < pageCount; page++) {
      const nextCursor = `0:${(page + 1) * 1000}:0`;
      MockApiClient.addMockResponse({
        url,
        body: [{version: `release-${page}`, date: '2017-10-16T00:00:00Z'}],
        headers: {
          Link: `<${url}>; rel="next"; results="${page < pageCount - 1}"; cursor="${nextCursor}"`,
        },
        match: page ? [MockApiClient.matchQuery({cursor: `0:${page * 1000}:0`})] : [],
        asyncDelay: 1,
      });
    }

    const {result} = renderHookWithProviders(
      () =>
        useReleaseStats({
          datetime: {period: '14d', start: null, end: null, utc: null},
          environments: [],
          projects: [1],
        }),
      {organization}
    );

    await waitFor(() => expect(result.current.releases).toHaveLength(pageCount));
  });
});
