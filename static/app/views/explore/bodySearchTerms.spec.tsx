import {MutableSearch} from 'sentry/utils/tokenizeSearch';

import {getBodySearchTerms} from './bodySearchTerms';

describe('getBodySearchTerms', () => {
  it('returns each free-text token', () => {
    const terms = getBodySearchTerms(new MutableSearch('billing success'), ['message']);

    expect(terms).toEqual(['billing', 'success']);
  });

  it('splits a wildcard filter value into a term per segment', () => {
    const terms = getBodySearchTerms(new MutableSearch('message:*billing*success*'), [
      'message',
    ]);

    expect(terms).toEqual(['billing', 'success']);
  });

  it('splits a free-text token that contains wildcards', () => {
    const terms = getBodySearchTerms(new MutableSearch('foo*bar'), ['message']);

    expect(terms).toEqual(['foo', 'bar']);
  });

  it('reads cross-attribute filter values when * is a body field', () => {
    const terms = getBodySearchTerms(new MutableSearch('*:*billing*success* *:<nil>'), [
      'message',
      '*',
    ]);

    expect(terms).toEqual(['billing', 'success', '<nil>']);
  });

  it('ignores cross-attribute filter values when * is not a body field', () => {
    const terms = getBodySearchTerms(new MutableSearch('*:*billing*'), [
      'span.description',
    ]);

    expect(terms).toEqual([]);
  });

  it('keeps a filter value with no wildcards as a single term', () => {
    const terms = getBodySearchTerms(new MutableSearch('message:api.access'), [
      'message',
    ]);

    expect(terms).toEqual(['api.access']);
  });

  it('reads the given body field for span descriptions', () => {
    const terms = getBodySearchTerms(new MutableSearch('span.description:*db*query*'), [
      'span.description',
    ]);

    expect(terms).toEqual(['db', 'query']);
  });

  it('skips a regex filter value', () => {
    const terms = getBodySearchTerms(new MutableSearch('message://^GET .*//'), [
      'message',
    ]);

    expect(terms).toEqual([]);
  });

  it('keeps other terms when a regex filter is also present', () => {
    const terms = getBodySearchTerms(new MutableSearch('message://^GET// billing'), [
      'message',
    ]);

    expect(terms).toEqual(['billing']);
  });

  it('skips negated and list filter values', () => {
    const terms = getBodySearchTerms(new MutableSearch('!message:noise message:[a,b]'), [
      'message',
    ]);

    expect(terms).toEqual([]);
  });
});
