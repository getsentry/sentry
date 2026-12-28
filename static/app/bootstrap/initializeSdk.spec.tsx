import * as Sentry from '@sentry/react';

import {ERROR_MAP as origErrorMap} from 'sentry/utils/requestError/requestError';

import {
  addAccountTag,
  addEndpointTagToRequestError,
  getSessionAttributesFromTags,
  initializeSdk,
  isEventWithFileUrl,
  isFilteredRequestErrorEvent,
  isWalletProviderError,
  SESSIONS_V2_BROWSER_SESSION_OPTIONS,
} from './initializeSdk';

const ERROR_MAP: Record<number, string | undefined> = {
  ...origErrorMap,
  // remove `UndefinedResponseBodyError` since we don't filter those
  200: undefined,
};

describe('initializeSdk', () => {
  beforeAll(() => {
    window.__initialData = {...window.__initialData, customerDomain: null};
  });

  // This is a regression test for Sentry incident inc-433
  // We need to make sure that /^\// is included in the list of tracePropagationTargets
  // so that we can have frontend to backend tracing.
  it('enables distributed tracing to sentry api endpoint', () => {
    initializeSdk({
      ...window.__initialData,
      apmSampling: 1,
      sentryConfig: {
        allowUrls: [],
        dsn: '',
        release: '',
        tracePropagationTargets: ['other', 'stuff'],
      },
    });

    expect(Sentry.init).toHaveBeenCalledWith(
      expect.objectContaining({tracePropagationTargets: expect.arrayContaining([/^\//])})
    );
  });

  it('keeps console breadcrumbs without forwarding console calls as logs', () => {
    initializeSdk({
      ...window.__initialData,
      sentryConfig: {allowUrls: [], dsn: '', release: '', tracePropagationTargets: []},
    });

    const options = jest.mocked(Sentry.init).mock.lastCall?.[0];
    expect(options?.integrations).not.toContainEqual(
      expect.objectContaining({name: 'ConsoleLogs'})
    );

    const crumb = {category: 'console', message: 'Loading widget'};
    expect(options?.beforeBreadcrumb?.(crumb, {})).toEqual(crumb);
    expect(
      options?.beforeBreadcrumb?.(
        {category: 'console', message: 'Hey, you opened the console!'},
        {}
      )
    ).toBeNull();
  });

  it('drops unhandled rejections from crypto wallet extensions', () => {
    initializeSdk({
      ...window.__initialData,
      apmSampling: 1,
      sentryConfig: {allowUrls: [], dsn: '', release: '', tracePropagationTargets: []},
    });

    const beforeSend = jest.mocked(Sentry.init).mock.lastCall?.[0]?.beforeSend;
    const event = {
      type: undefined,
      exception: {
        values: [
          {
            type: 'UnhandledRejection',
            value: 'Object captured as promise rejection with keys: code, message',
          },
        ],
      },
    };

    expect(
      beforeSend?.(event, {
        originalException: {
          code: 4900,
          message: 'The provider is disconnected from all chains.',
        },
      })
    ).toBeNull();
  });

  describe('sessions v2', () => {
    const sentryConfig = {
      allowUrls: [],
      dsn: '',
      release: '',
      tracePropagationTargets: [],
    };
    const integrationNames = () => {
      const integrations = jest.mocked(Sentry.init).mock.lastCall?.[0]?.integrations;
      return (Array.isArray(integrations) ? integrations : [])
        .filter(Boolean)
        .map(integration => integration.name);
    };

    it('is off by default', () => {
      initializeSdk({...window.__initialData, sentryConfig});

      const options = jest.mocked(Sentry.init).mock.lastCall?.[0];
      expect(options).not.toHaveProperty('_experiments');
      expect(options).not.toHaveProperty('sessionsV2');
      expect(integrationNames()).not.toContain('BrowserSession');
      expect(integrationNames()).not.toContain('SentrySessionAccount');
    });

    it('is off when the option is off', () => {
      initializeSdk({
        ...window.__initialData,
        sentryConfig: {...sentryConfig, sessionsV2: false},
      });

      const options = jest.mocked(Sentry.init).mock.lastCall?.[0];
      expect(options).not.toHaveProperty('_experiments');
      expect(options).not.toHaveProperty('sessionsV2');
      expect(integrationNames()).not.toContain('BrowserSession');
    });

    it('opts in with one session per visit when the option is on', () => {
      initializeSdk({
        ...window.__initialData,
        sentryConfig: {...sentryConfig, sessionsV2: true},
      });

      const options = jest.mocked(Sentry.init).mock.lastCall?.[0];
      expect(options?._experiments).toEqual({sessionsV2: true});
      // Not an SDK option: only the frontend reads it.
      expect(options).not.toHaveProperty('sessionsV2');
      expect(SESSIONS_V2_BROWSER_SESSION_OPTIONS).toEqual({lifecycle: 'session'});
      expect(integrationNames()).toEqual(
        expect.arrayContaining(['BrowserSession', 'SentrySessionAccount'])
      );
    });

    it('tags errors with the account only when the option is on', () => {
      const event = () => ({type: undefined, tags: {'organization.slug': 'org-slug'}});

      initializeSdk({...window.__initialData, sentryConfig});
      let beforeSend = jest.mocked(Sentry.init).mock.lastCall?.[0]?.beforeSend;
      expect(beforeSend?.(event(), {})).toEqual(event());

      initializeSdk({
        ...window.__initialData,
        sentryConfig: {...sentryConfig, sessionsV2: true},
      });
      beforeSend = jest.mocked(Sentry.init).mock.lastCall?.[0]?.beforeSend;
      expect(beforeSend?.(event(), {})).toEqual({
        type: undefined,
        tags: {'organization.slug': 'org-slug', 'account.id': 'org-slug'},
      });
    });
  });
});

describe('getSessionAttributesFromTags', () => {
  it('names the account by the organization slug, with its plan', () => {
    expect(
      getSessionAttributesFromTags({
        organization: '1',
        'organization.slug': 'org-slug',
        plan: 'am3_team',
        'plan.name': 'Team',
        'plan.max_members': '10',
        sentry_version: '26.1.0',
        'customerDomain.subdomain': 'org-slug',
        endpoint: 'GET /dogs/',
      })
    ).toEqual({
      organization: '1',
      'organization.slug': 'org-slug',
      plan: 'am3_team',
      'plan.name': 'Team',
      sentry_version: '26.1.0',
      'customerDomain.subdomain': 'org-slug',
      'account.id': 'org-slug',
      'account.name': 'org-slug',
      'account.plan': 'am3_team',
    });
  });

  it('names the account by the customer domain until the organization loads', () => {
    expect(
      getSessionAttributesFromTags({'customerDomain.subdomain': 'org-slug'})
    ).toEqual({
      'customerDomain.subdomain': 'org-slug',
      'account.id': 'org-slug',
      'account.name': 'org-slug',
    });
  });

  it('has no account before an organization loads', () => {
    expect(getSessionAttributesFromTags({sentry_version: '26.1.0'})).toEqual({
      sentry_version: '26.1.0',
    });
  });

  it('leaves out cleared and missing plans', () => {
    expect(
      getSessionAttributesFromTags({
        'organization.slug': 'org-slug',
        plan: undefined,
        'plan.max_members': 'undefined',
      })
    ).toEqual({
      'organization.slug': 'org-slug',
      'account.id': 'org-slug',
      'account.name': 'org-slug',
    });
  });
});

describe('addAccountTag', () => {
  it('tags the account with the organization slug', () => {
    const event = {tags: {'organization.slug': 'org-slug'}};
    addAccountTag(event);
    expect(event.tags).toEqual({
      'organization.slug': 'org-slug',
      'account.id': 'org-slug',
    });
  });

  it('leaves events without an organization alone', () => {
    const event = {tags: {}};
    addAccountTag(event);
    expect(event.tags).toEqual({});
  });

  it('keeps an account tag that is already there', () => {
    const event = {tags: {'organization.slug': 'org-slug', 'account.id': 'other'}};
    addAccountTag(event);
    expect(event.tags['account.id']).toBe('other');
  });
});

describe('isWalletProviderError', () => {
  it.each([
    {code: 4001, message: 'User rejected the request.'},
    {code: 4900, message: 'The provider is disconnected from all chains.'},
    {code: -32603, message: 'Internal JSON-RPC error.'},
    {code: -32000, message: 'execution reverted', data: '0x'},
  ])('recognizes provider error $code', error => {
    expect(isWalletProviderError(error)).toBe(true);
  });

  it.each([
    ['Error instances', Object.assign(new Error('Disconnected'), {code: 4900})],
    ['HTTP status codes', {code: 404, message: 'Not Found'}],
    ['string codes', {code: 'ECONNRESET', message: 'socket hang up'}],
    ['objects without a message', {code: 4001}],
    ['strings', 'User rejected the request.'],
    ['undefined', undefined],
  ])('rejects %s', (_, error) => {
    expect(isWalletProviderError(error)).toBe(false);
  });
});

describe('isFilteredRequestErrorEvent', () => {
  const methods = ['GET', 'POST', 'PUT', 'DELETE'];
  const stati = [200, 400, 401, 402, 403, 404, 429];

  describe('matching error type, matching message', () => {
    for (const method of methods) {
      describe(`${method} requests`, () => {
        for (const status of stati) {
          // We have to filter out falsy values here because 200 isn't in `ERROR_MAP`
          // and will never appear with any other error name besides `RequestError`
          for (const errorName of ['RequestError', ERROR_MAP[status]].filter(Boolean)) {
            describe('main error', () => {
              it(`recognizes ${status} ${method} events of type ${errorName}`, () => {
                const event = {
                  exception: {
                    values: [
                      {type: errorName, value: `${method} /dogs/are/great/ ${status}`},
                    ],
                  },
                };

                expect(isFilteredRequestErrorEvent(event)).toBeTruthy();
              });
            });

            describe('cause error', () => {
              it(`recognizes ${status} ${method} events of type ${errorName} as causes`, () => {
                const event = {
                  exception: {
                    values: [
                      {type: errorName, value: `${method} /dogs/are/great/ ${status}`},
                      {type: 'InsufficientTreatsError', value: 'Not enough treats!'},
                    ],
                  },
                };

                expect(isFilteredRequestErrorEvent(event)).toBeTruthy();
              });
            });
          }
        }
      });
    }
  });

  describe('matching error type, non-matching message', () => {
    for (const status of stati) {
      // We have to filter out falsy values here because 200 isn't in `ERROR_MAP`
      // and will never appear with any other error name besides `RequestError`
      for (const errorName of ['RequestError', ERROR_MAP[status]].filter(Boolean)) {
        describe('main error', () => {
          it(`rejects other errors of type ${errorName}`, () => {
            const event = {
              exception: {
                values: [
                  {type: errorName, value: "Failed to fetch requested object: 'ball'"},
                ],
              },
            };

            expect(isFilteredRequestErrorEvent(event)).toBeFalsy();
          });
        });

        describe('cause error', () => {
          it(`rejects other errors of type ${errorName} as causes`, () => {
            const event = {
              exception: {
                values: [
                  {type: errorName, value: "Failed to fetch requested object: 'ball'"},
                  {type: 'InsufficientTreatsError', value: 'Not enough treats!'},
                ],
              },
            };

            expect(isFilteredRequestErrorEvent(event)).toBeFalsy();
          });
        });
      }
    }
  });

  describe('requests that never got a response', () => {
    for (const method of [...methods, 'PATCH']) {
      it(`recognizes ${method} RequestErrors without a status`, () => {
        const event = {
          exception: {values: [{type: 'RequestError', value: `${method} /assistant/`}]},
        };

        expect(isFilteredRequestErrorEvent(event)).toBeTruthy();
      });
    }

    it('recognizes RequestErrors without a status as causes', () => {
      const event = {
        exception: {
          values: [
            {type: 'RequestError', value: 'GET /assistant/'},
            {type: 'InsufficientTreatsError', value: 'Not enough treats!'},
          ],
        },
      };

      expect(isFilteredRequestErrorEvent(event)).toBeTruthy();
    });

    it('rejects RequestErrors with a non-numeric status', () => {
      const event = {
        exception: {values: [{type: 'RequestError', value: 'GET /assistant/ n/a'}]},
      };

      expect(isFilteredRequestErrorEvent(event)).toBeFalsy();
    });

    it('rejects other error types without a status', () => {
      const event = {
        exception: {values: [{type: 'InternalServerError', value: 'GET /assistant/'}]},
      };

      expect(isFilteredRequestErrorEvent(event)).toBeFalsy();
    });
  });

  describe('non-matching error type, non-matching message', () => {
    it('rejects other errors', () => {
      const event = {
        exception: {
          values: [{type: 'UncaughtSquirrelError', value: 'Squirrel was not caught'}],
        },
      };

      expect(isFilteredRequestErrorEvent(event)).toBeFalsy();
    });

    it('rejects other errors as causes', () => {
      const event = {
        exception: {
          values: [
            {type: 'UncaughtSquirrelError', value: 'Squirrel was not caught'},
            {type: 'InsufficientTreatsError', value: 'Not enough treats!'},
          ],
        },
      };

      expect(isFilteredRequestErrorEvent(event)).toBeFalsy();
    });
  });
});

describe('isEventWithFileUrl', () => {
  it('recognizes events with `file://` urls', () => {
    const event = {request: {url: 'file://dogs/are/great.html'}};

    expect(isEventWithFileUrl(event)).toBeTruthy();
  });

  it('rejects events with other urls', () => {
    const event = {request: {url: 'http://dogs.are.great'}};

    expect(isEventWithFileUrl(event)).toBeFalsy();
  });

  it('rejects events without urls', () => {
    const event = {};

    expect(isEventWithFileUrl(event)).toBeFalsy();
  });
});

describe('addEndpointTagToRequestError', () => {
  it('adds `endpoint` tag to events with matching message`', () => {
    const event = {
      exception: {values: [{type: 'RequestError', value: 'GET /dogs/are/great/ 500'}]},
      tags: {},
    };

    addEndpointTagToRequestError(event);

    expect(event.tags).toEqual({endpoint: 'GET /dogs/are/great/'});
  });

  it("doesn't add `endpoint` tag to events with non-matching message", () => {
    const nonmatchingMessages = [
      'RequestError with no endpoint for some reason',
      'Some other stuff is wrong with endpoint /dogs/are/great/',
      'This error has nothing to do with requests or endpoints at all',
    ];

    for (const msg of nonmatchingMessages) {
      const event = {exception: {values: [{type: 'RequestError', value: msg}]}, tags: {}};

      addEndpointTagToRequestError(event);

      expect(event.tags).toEqual({});
    }
  });

  it("doesn't add `endpoint` tag to events with no exception", () => {
    const event = {tags: {}};

    addEndpointTagToRequestError(event);

    expect(event.tags).toEqual({});
  });
});
