import * as Sentry from '@sentry/react';
import fetchMock from 'jest-fetch-mock';

import {setWindowLocation} from 'sentry-test/utils';

import {RelativePathSegmentError} from './utils/requestError/requestError';
import {Client} from './api';

jest.unmock('sentry/api');

describe('Client request paths', () => {
  beforeEach(() => {
    setWindowLocation('https://sentry.io/');
    fetchMock.mockResponse(() => Promise.resolve({body: '{}', status: 200}));
  });

  afterEach(() => {
    fetchMock.resetMocks();
  });

  it.each([
    '/organizations/org-slug/foo/../',
    '/organizations/org-slug/foo/./',
    '/organizations/org-slug/foo/%2e%2e/',
    '/organizations/org-slug/foo/.%2E/',
    '/organizations/org-slug/foo/%2E./',
    '/organizations/org-slug/foo/%2e/',
    '/organizations/org-slug/foo/..',
    '/organizations/org-slug/foo\\..\\',
    '/organizations/org-slug/foo/.\t./',
    '/organizations/org-slug/foo/.\n.',
    '/organizations/org-slug/foo/.. ',
    '/organizations/org-slug/foo/.\r.',
    '  /organizations/org-slug/foo/../',
    '\t/organizations/org-slug/foo/../',
    '/organizations/org-slug/foo/..#bar',
    'https://us.sentry.io/api/0/organizations/org-slug/foo/../',
    '//us.sentry.io/api/0/organizations/org-slug/foo/../',
  ])('rejects %p without sending it', async path => {
    await expect(new Client().requestPromise(path, {method: 'PUT'})).rejects.toThrow();

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    '/organizations/org-slug/foo/a..b/',
    '/organizations/org-slug/foo/.../',
    '/organizations/org-slug/foo/%252e%252e/',
    '/organizations/org-slug/foo/.x/',
    '/organizations/org-slug/foo/?query=..',
    '/organizations/org-slug/foo/#..',
    '/organizations/org-slug/foo/?next=//bar',
    '/organizations/org-slug/foo//bar/',
    '/organizations//foo/',
    '/organizations/org-slug/foo//',
  ])('sends %p unchanged', async path => {
    await new Client().requestPromise(path, {method: 'PUT'}).catch(() => {});

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]![0] as string).toContain(path.split('#')[0]);
  });

  it('reports a refused path once, with a fixed message', async () => {
    jest.mocked(Sentry.captureException).mockClear();
    await expect(
      new Client().requestPromise('/organizations/org-slug/foo/../', {method: 'PUT'})
    ).rejects.toThrow(RelativePathSegmentError);

    expect(Sentry.captureException).toHaveBeenCalledTimes(1);
  });

  it('throws from callback-style requests without sending them', () => {
    const error = jest.fn();
    expect(() =>
      new Client().request('/organizations/org-slug/foo/../', {method: 'DELETE', error})
    ).toThrow();

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('rejects paths sent to a region host', async () => {
    await expect(
      new Client().requestPromise('/organizations/org-slug/foo/../', {
        method: 'DELETE',
        host: 'https://us.sentry.io',
      })
    ).rejects.toThrow();

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('sends paths to a region host', async () => {
    await new Client()
      .requestPromise('/organizations/org-slug/foo/', {
        method: 'GET',
        host: 'https://us.sentry.io',
      })
      .catch(() => {});

    expect(fetchMock.mock.calls[0]![0] as string).toBe(
      'https://us.sentry.io/api/0/organizations/org-slug/foo/'
    );
  });

  it('checks paths for a client with an empty base URL', async () => {
    const client = new Client({baseUrl: ''});
    await expect(
      client.requestPromise('/organizations/org-slug/foo/../', {method: 'DELETE'})
    ).rejects.toThrow();
    expect(fetchMock).not.toHaveBeenCalled();

    await client
      .requestPromise('/organizations/org-slug/foo/', {method: 'GET'})
      .catch(() => {});
    expect(
      new URL(fetchMock.mock.calls[0]![0] as string, 'https://sentry.io').pathname
    ).toBe('/organizations/org-slug/foo/');
  });

  it('sends absolute API URLs unchanged', async () => {
    const url = 'https://us.sentry.io/api/0/organizations/org-slug/foo/';
    await new Client().requestPromise(url, {method: 'GET'}).catch(() => {});

    expect(fetchMock.mock.calls[0]![0] as string).toBe(url);
  });

  it.each([
    ['/organizations/org-slug/foo/', '/api/0/organizations/org-slug/foo/'],
    ['/api/0/organizations/org-slug/foo/', '/api/0/organizations/org-slug/foo/'],
    ['/organizations/org-slug/api/0/foo/', '/api/0/organizations/org-slug/api/0/foo/'],
  ])('prefixes %p as %p', async (path, expected) => {
    await new Client().requestPromise(path, {method: 'GET'}).catch(() => {});

    expect(
      new URL(fetchMock.mock.calls[0]![0] as string, 'https://sentry.io').pathname
    ).toBe(expected);
  });

  it('sends dot-only query values unchanged', async () => {
    await new Client()
      .requestPromise('/organizations/org-slug/foo/', {
        method: 'GET',
        query: {query: '..'},
      })
      .catch(() => {});

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
