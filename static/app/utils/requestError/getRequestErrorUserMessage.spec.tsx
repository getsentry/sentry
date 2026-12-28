import type {ResponseMeta} from 'sentry/types/api';

import {getRequestErrorUserMessage} from './getRequestErrorUserMessage';
import {RequestError} from './requestError';

describe('getRequestErrorUserMessage', () => {
  it('returns string detail from the API when present', () => {
    const err = new RequestError('GET', '/api/', new Error('x'), {
      status: 500,
      responseJSON: {detail: 'Custom server message'},
    } as ResponseMeta);
    expect(getRequestErrorUserMessage(err)).toBe('Custom server message');
  });

  it('returns message from object detail when present', () => {
    const err = new RequestError('GET', '/api/', new Error('x'), {
      status: 400,
      responseJSON: {detail: {message: 'Structured detail'}},
    } as ResponseMeta);
    expect(getRequestErrorUserMessage(err)).toBe('Structured detail');
  });

  it('returns details from an array response when present', () => {
    const err = new RequestError('POST', '/api/', new Error('x'), {
      status: 400,
      responseJSON: [{details: 'Invalid OTP'}],
    } as ResponseMeta);
    expect(getRequestErrorUserMessage(err)).toBe('Invalid OTP');
  });

  it('adds the error ID so support can find the failure', () => {
    const err = new RequestError('POST', '/api/', new Error('x'), {
      status: 500,
      responseJSON: {detail: 'Something went wrong.', errorId: 'abc123'},
    } as ResponseMeta);
    expect(getRequestErrorUserMessage(err)).toBe(
      'Something went wrong. (Error ID: abc123)'
    );
  });

  it.each([
    [{non_field_errors: ['Pick a project']}, 'Pick a project'],
    [{nonFieldErrors: ['Pick a project']}, 'Pick a project'],
  ])('returns the first non-field error from %j', (responseJSON, expected) => {
    const err = new RequestError('POST', '/api/', new Error('x'), {
      status: 400,
      responseJSON,
    } as unknown as ResponseMeta);
    expect(getRequestErrorUserMessage(err, 'fallback')).toBe(expected);
  });

  it('maps 429 to rate-limit copy', () => {
    const err = new RequestError('GET', '/api/', new Error('x'), {
      status: 429,
    } as ResponseMeta);
    expect(getRequestErrorUserMessage(err)).toBe(
      'API requests have been temporarily rate-limited. Please wait a few minutes and try again.'
    );
  });

  it('uses the provided fallback for unknown RequestError shapes', () => {
    const err = new RequestError('GET', '/api/', new Error('x'), {
      status: 418,
    } as ResponseMeta);
    expect(getRequestErrorUserMessage(err, 'fallback')).toBe('fallback');
  });

  it('returns message for generic Error instances', () => {
    expect(getRequestErrorUserMessage(new Error('oops'))).toBe('oops');
  });

  it('returns fallback for non-errors', () => {
    expect(getRequestErrorUserMessage(null, 'nope')).toBe('nope');
  });
});
