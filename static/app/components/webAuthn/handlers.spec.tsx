import {encode} from 'cbor2';

import {handleSign} from './handlers';
import {WebAuthnMovedToOtherTabError} from './tabHandoff';

const credentialsDescriptor = Object.getOwnPropertyDescriptor(navigator, 'credentials');

function toBase64url(bytes: Uint8Array) {
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=/g, '');
}

/**
 * jsdom has no BroadcastChannel. This one delivers messages synchronously
 * to the other channels with the same name.
 */
class FakeBroadcastChannel extends EventTarget {
  static channels = new Set<FakeBroadcastChannel>();

  constructor(readonly name: string) {
    super();
    FakeBroadcastChannel.channels.add(this);
  }

  postMessage(data: unknown) {
    for (const channel of FakeBroadcastChannel.channels) {
      if (channel !== this && channel.name === this.name) {
        channel.dispatchEvent(new MessageEvent('message', {data}));
      }
    }
  }

  close() {
    FakeBroadcastChannel.channels.delete(this);
  }
}

function rejectOnAbort({signal}: CredentialRequestOptions) {
  return new Promise((_resolve, reject) => {
    signal?.addEventListener('abort', () =>
      reject(new DOMException('Aborted', 'AbortError'))
    );
  });
}

describe('handleSign', () => {
  const webAuthnAuthenticationData = toBase64url(
    encode({challenge: new Uint8Array([1, 2, 3])})
  );
  const get = jest.fn().mockResolvedValue(null);

  beforeAll(() => {
    Object.defineProperty(window, 'BroadcastChannel', {
      configurable: true,
      value: FakeBroadcastChannel,
    });
  });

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

  afterAll(() => {
    Reflect.deleteProperty(window, 'BroadcastChannel');
  });

  it('aborts the credentials request when the caller aborts', async () => {
    get.mockImplementationOnce(rejectOnAbort);
    const controller = new AbortController();

    const assertion = handleSign({webAuthnAuthenticationData}, controller.signal);
    controller.abort();

    await expect(assertion).rejects.toThrow('Aborted');
    expect(get).toHaveBeenCalledWith(
      expect.objectContaining({publicKey: {challenge: new Uint8Array([1, 2, 3])}})
    );
  });

  it('rejects when another tab starts an assertion', async () => {
    get.mockImplementationOnce(rejectOnAbort);
    const otherTab = new FakeBroadcastChannel('sentry-webauthn');

    const assertion = handleSign({webAuthnAuthenticationData});
    otherTab.postMessage({type: 'claim'});

    await expect(assertion).rejects.toBeInstanceOf(WebAuthnMovedToOtherTabError);
    otherTab.close();
  });

  it('tells other tabs to stop their assertion', async () => {
    const otherTab = new FakeBroadcastChannel('sentry-webauthn');
    const onMessage = jest.fn();
    otherTab.addEventListener('message', onMessage);

    await handleSign({webAuthnAuthenticationData});

    expect(onMessage).toHaveBeenCalledWith(
      expect.objectContaining({data: {type: 'claim'}})
    );
    otherTab.close();
  });
});
