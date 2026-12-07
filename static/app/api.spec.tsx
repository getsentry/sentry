import {createMemoryRouter} from 'react-router';
import * as Sentry from '@sentry/react';
import fetchMock from 'jest-fetch-mock';
import Cookies from 'js-cookie';

import {waitFor} from 'sentry-test/reactTestingLibrary';
import {setWindowLocation} from 'sentry-test/utils';

import {PROJECT_MOVED} from './constants/apiErrorCodes';
import type {ResponseMeta} from './types/api';
import {RequestError} from './utils/requestError/requestError';
import {testableWindowLocation} from './utils/testableWindowLocation';
import {
  Client,
  initApiClientErrorHandling,
  registerApiErrorHandler,
  Request,
  withCurrentPageAsNext,
} from './api';

jest.unmock('sentry/api');

describe('api', () => {
  let api: Client;

  beforeEach(() => {
    api = new MockApiClient();
    setWindowLocation('https://sentry.io/');
  });

  afterEach(() => {
    fetchMock.resetMocks();
  });

  describe('Client', () => {
    describe('cancel()', () => {
      it('should abort any open XHR requests', () => {
        const abort1 = jest.fn();
        const abort2 = jest.fn();

        const req1 = new Request(new Promise(() => null), {abort: abort1} as any);
        const req2 = new Request(new Promise(() => null), {abort: abort2} as any);

        api.activeRequests = {1: req1, 2: req2};

        api.clear();

        expect(req1.aborter?.abort).toHaveBeenCalledTimes(1);
        expect(req2.aborter?.abort).toHaveBeenCalledTimes(1);
      });

      it('aborts an in-flight fetch request', async () => {
        fetchMock.mockResponse(() => '');
        const request = new Client().request('/test');

        request.cancel();

        await expect(request.requestPromise).rejects.toHaveProperty('name', 'AbortError');
      });
    });

    describe('metrics', () => {
      beforeEach(() => {
        jest.mocked(Sentry.metrics.count).mockClear();
        jest.mocked(Sentry.metrics.distribution).mockClear();
      });

      it('records the request duration with the sanitized url', async () => {
        fetchMock.mockResponse(() => '{}');
        const success = jest.fn();

        new Client().request('/organizations/org-slug/issues/123/', {success});

        await waitFor(() => expect(success).toHaveBeenCalled());
        expect(Sentry.metrics.distribution).toHaveBeenCalledWith(
          'ui.api-request',
          expect.any(Number),
          {
            unit: 'millisecond',
            attributes: {
              status: 200,
              outcome: 'success',
              url: '/organizations/{orgSlug}/issues/{issueId}/',
              method: 'GET',
            },
          }
        );
      });

      it('records the request duration when a global error handler skips the error handler', async () => {
        fetchMock.mockResponse(() => ({status: 401, body: '{}'}));
        const unregister = registerApiErrorHandler(() => true);
        const error = jest.fn();
        const complete = jest.fn();

        new Client().request('/test/', {error, complete});

        await waitFor(() => expect(complete).toHaveBeenCalled());
        unregister();
        expect(error).not.toHaveBeenCalled();
        expect(Sentry.metrics.distribution).toHaveBeenCalledWith(
          'ui.api-request',
          expect.any(Number),
          {
            unit: 'millisecond',
            attributes: {status: 401, outcome: 'error', url: '/test/', method: 'GET'},
          }
        );
      });

      it('counts an abort once when a request is cancelled repeatedly', () => {
        const client = new Client();
        client.activeRequests = {1: new Request(new Promise(() => null))};

        client.clear();
        client.clear();

        expect(Sentry.metrics.count).toHaveBeenCalledTimes(1);
        expect(Sentry.metrics.count).toHaveBeenCalledWith('ui.api-request.abort', 1);
      });

      it('does not record a duration for a cancelled request that completes', async () => {
        fetchMock.mockResponse(() => '{}');
        const request = new Client().request('/test/', {skipAbort: true});
        request.cancel();
        await request.requestPromise;
        await new Promise(resolve => setTimeout(resolve, 0));

        expect(Sentry.metrics.distribution).not.toHaveBeenCalled();
      });
    });

    describe('requestPromise()', () => {
      it('rejects with a RequestError when the fetch itself fails', async () => {
        fetchMock.mockReject(new TypeError('Failed to fetch'));

        const error = await new Client().requestPromise('/test/').catch(e => e);

        expect(error).toBeInstanceOf(RequestError);
        expect(error.status).toBeUndefined();
      });

      it('stays unsettled when the request is cancelled', async () => {
        fetchMock.mockResponse(() => '');
        const client = new Client();
        const settled = jest.fn();

        client.requestPromise('/test/').then(settled, settled);
        client.clear();
        await new Promise(resolve => setTimeout(resolve, 0));

        expect(settled).not.toHaveBeenCalled();
      });
    });
  });

  it('does not call success callback if 302 was returned because of a project slug change', () => {
    const successCb = jest.fn();
    api.activeRequests = {
      id: {alive: true, requestPromise: new Promise(() => null), cancel: jest.fn()},
    };
    api.wrapCallback(
      'id',
      successCb
    )({
      responseJSON: {
        detail: {code: PROJECT_MOVED, message: '...', extra: {slug: 'new-slug'}},
      },
    });
    expect(successCb).not.toHaveBeenCalled();
  });

  it('handles error callback', () => {
    jest.spyOn(api, 'wrapCallback').mockImplementation((_id: string, func: any) => func);
    const errorCb = jest.fn();
    const args = ['test', true, 1] as unknown as [ResponseMeta, string, string];
    api.handleRequestError(
      {id: 'test', path: 'test', requestOptions: {error: errorCb}},
      ...args
    );

    expect(errorCb).toHaveBeenCalledWith(...args);
  });

  it('handles undefined error callback', () => {
    expect(() =>
      api.handleRequestError(
        {id: 'test', path: 'test', requestOptions: {}},
        {} as ResponseMeta,
        '',
        'test'
      )
    ).not.toThrow();
  });

  it('registers and unregisters global error handlers', async () => {
    const errorHandler = jest.fn(() => false);
    const unregister = registerApiErrorHandler(errorHandler);
    const client = new Client();

    fetchMock.mockResponseOnce(JSON.stringify({detail: 'Nope'}), {status: 500});
    await expect(client.requestPromise('/first/')).rejects.toBeDefined();
    expect(errorHandler).toHaveBeenCalledTimes(1);

    unregister();

    fetchMock.mockResponseOnce(JSON.stringify({detail: 'Still nope'}), {status: 500});
    await expect(client.requestPromise('/second/')).rejects.toBeDefined();
    expect(errorHandler).toHaveBeenCalledTimes(1);
  });

  it('does not expire the session for primary-email-verification-required', async () => {
    const unregister = initApiClientErrorHandling();
    const client = new Client();

    fetchMock.mockResponseOnce(
      JSON.stringify({
        detail: {
          code: 'primary-email-verification-required',
          message: 'Primary email verification required.',
          extra: {username: 'foo@example.com'},
        },
      }),
      {status: 401}
    );

    await expect(
      client.requestPromise('/users/me/authenticators/totp/enroll/', {method: 'POST'})
    ).rejects.toBeInstanceOf(RequestError);
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();
    unregister();
  });

  describe('SPA auth redirects', () => {
    let client: Client;
    let router: ReturnType<typeof createMemoryRouter>;
    let unregister: (() => void) | undefined;

    beforeEach(() => {
      router = createMemoryRouter([{path: '*'}], {
        initialEntries: ['/previous/', '/current/'],
      });

      jest.isolateModules(() => {
        jest.doMock('./constants', () => ({
          ...jest.requireActual('./constants'),
          EXPERIMENTAL_SPA: true,
        }));
        const spaApi = jest.requireActual<typeof import('./api')>('./api');
        const {ConfigStore} =
          jest.requireActual<typeof import('./stores/configStore')>(
            './stores/configStore'
          );
        ConfigStore.set('features', new Set());
        spaApi.setApiNavigate(router.navigate.bind(router));
        unregister = spaApi.initApiClientErrorHandling();
        client = new spaApi.Client();
      });
    });

    afterEach(() => {
      unregister?.();
      unregister = undefined;
      router.dispose();
      jest.dontMock('./constants');
      Cookies.remove('session_expired');
    });

    it.each([
      {detail: {code: 'not-authenticated'}, destination: '/auth/login/'},
      {
        detail: {
          code: 'member-disabled-over-limit',
          extra: {next: '/organizations/org-slug/disabled-member/'},
        },
        destination: '/organizations/org-slug/disabled-member/',
      },
    ])(
      'replaces the current page when redirecting to $destination',
      async ({detail, destination}) => {
        fetchMock.mockResponseOnce(JSON.stringify({detail}), {status: 401});
        client.request('/test/');

        await waitFor(() => expect(router.state.location.pathname).toBe(destination));
        await router.navigate(-1);
        expect(router.state.location.pathname).toBe('/previous/');
      }
    );
  });

  describe('sso-required', () => {
    it('redirects to the SSO login with the current page as next', async () => {
      setWindowLocation(
        'https://acme.sentry.io/issues/123/?project=1&query=is%3Aunresolved#events'
      );
      const unregister = initApiClientErrorHandling();
      const client = new Client();

      fetchMock.mockResponseOnce(
        JSON.stringify({
          detail: {
            code: 'sso-required',
            message: 'Must login via SSO',
            extra: {
              loginUrl:
                'https://acme.sentry.io/auth/login/acme/?next=https%3A%2F%2Facme.sentry.io%2F',
              organizationSlug: 'acme',
            },
          },
        }),
        {status: 401}
      );
      // The handler swallows the response, so the request promise never settles
      client.request('/organizations/acme/');

      await waitFor(() => expect(testableWindowLocation.assign).toHaveBeenCalledTimes(1));
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        'https://acme.sentry.io/auth/login/acme/?next=' +
          encodeURIComponent(
            'https://acme.sentry.io/issues/123/?project=1&query=is%3Aunresolved#events'
          ).replace(/%20/g, '+')
      );
      unregister();
    });

    it('adds next when the login url has none', () => {
      setWindowLocation('https://sentry.io/organizations/acme/dashboards/');
      expect(withCurrentPageAsNext('/auth/login/acme/')).toBe(
        'https://sentry.io/auth/login/acme/?next=https%3A%2F%2Fsentry.io%2Forganizations%2Facme%2Fdashboards%2F'
      );
    });

    it('returns a missing or unparseable login url unchanged', () => {
      setWindowLocation('https://sentry.io/organizations/acme/issues/');
      expect(withCurrentPageAsNext('')).toBe('');
      expect(withCurrentPageAsNext('http://[bad')).toBe('http://[bad');
    });

    it('keeps the origin of a customer-domain login url', () => {
      setWindowLocation('https://sentry.io/organizations/acme/issues/');
      expect(withCurrentPageAsNext('https://acme.sentry.io/auth/login/acme/')).toBe(
        'https://acme.sentry.io/auth/login/acme/?next=https%3A%2F%2Fsentry.io%2Forganizations%2Facme%2Fissues%2F'
      );
    });
  });
});
