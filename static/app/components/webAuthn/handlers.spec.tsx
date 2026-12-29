import {encode} from 'cbor2';

import {handleSign} from './handlers';

const credentialsDescriptor = Object.getOwnPropertyDescriptor(navigator, 'credentials');

function toBase64url(bytes: Uint8Array) {
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=/g, '');
}

describe('handleSign', () => {
  const webAuthnAuthenticationData = toBase64url(
    encode({challenge: new Uint8Array([1, 2, 3])})
  );
  const get = jest.fn().mockResolvedValue(null);

  beforeEach(() => {
    Object.defineProperty(navigator, 'credentials', {configurable: true, value: {get}});
  });

  afterEach(() => {
    get.mockClear();

    if (credentialsDescriptor) {
      Object.defineProperty(navigator, 'credentials', credentialsDescriptor);
    } else {
      Reflect.deleteProperty(navigator, 'credentials');
    }
  });

  it('passes the abort signal to the credentials request', async () => {
    const controller = new AbortController();

    await handleSign({webAuthnAuthenticationData}, controller.signal);

    expect(get).toHaveBeenCalledWith({
      publicKey: {challenge: new Uint8Array([1, 2, 3])},
      signal: controller.signal,
    });
  });
});
