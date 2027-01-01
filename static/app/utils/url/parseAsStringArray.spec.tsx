import {useQueryState} from 'nuqs';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {parseAsStringArray} from './parseAsStringArray';

describe('parseAsStringArray', () => {
  it('falls back to an empty array when the param is absent', () => {
    const {result} = renderHookWithProviders(() =>
      useQueryState('project', parseAsStringArray)
    );

    expect(result.current[0]).toEqual([]);
  });

  it('reads a single value as a one-item array', () => {
    const {result} = renderHookWithProviders(
      () => useQueryState('project', parseAsStringArray),
      {
        initialRouterConfig: {
          location: {pathname: '/mock-pathname/', query: {project: '1'}},
        },
      }
    );

    expect(result.current[0]).toEqual(['1']);
  });

  // `decodeList` treated a blank value as no value at all. Without this, a
  // filter sends an empty id to the API instead of applying no filter.
  it('treats a present-but-empty param as no value', () => {
    const {result} = renderHookWithProviders(
      () => useQueryState('project', parseAsStringArray),
      {
        initialRouterConfig: {
          location: {pathname: '/mock-pathname/', query: {project: ''}},
        },
      }
    );

    expect(result.current[0]).toEqual([]);
  });

  // Sentry encodes list params as repeated keys, so this is the case that rules
  // out nuqs' parseAsArrayOf, which splits one delimited value instead.
  it('reads every value of a repeated key', () => {
    const {result} = renderHookWithProviders(
      () => useQueryState('project', parseAsStringArray),
      {
        initialRouterConfig: {
          location: {pathname: '/mock-pathname/', query: {project: ['1', '2']}},
        },
      }
    );

    expect(result.current[0]).toEqual(['1', '2']);
  });
});
