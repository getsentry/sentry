import {toast} from '@sentry/scraps/toast';

import {RequestError} from 'sentry/utils/requestError/requestError';

import {FormModel} from './model';

describe('FormModel', () => {
  beforeEach(() => {
    jest.spyOn(toast, 'error');
  });

  it('shows the detail from the server when a submit fails', () => {
    const error = new RequestError('POST', '/test/', new Error('test'));
    error.responseJSON = {detail: 'This slug is reserved.'};

    new FormModel().submitError(error);

    expect(toast.error).toHaveBeenCalledWith('This slug is reserved.');
  });

  it('hides the message of errors that are not from the server', () => {
    const error: Error & {responseJSON?: unknown} = new TypeError('x is undefined');

    new FormModel().submitError(error);

    expect(toast.error).toHaveBeenCalledWith('Unknown error while saving');
  });
});
