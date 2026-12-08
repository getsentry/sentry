const CHANNEL_NAME = 'sentry-webauthn';

/**
 * Raised when another tab starts a WebAuthn ceremony while this tab is
 * waiting on one.
 */
export class WebAuthnMovedToOtherTabError extends Error {
  name = 'WebAuthnMovedToOtherTabError';
}

let channel: BroadcastChannel | null = null;

function getChannel() {
  if (typeof BroadcastChannel === 'undefined') {
    return null;
  }
  channel ??= new BroadcastChannel(CHANNEL_NAME);
  return channel;
}

/**
 * Claims the WebAuthn prompt for this tab. Other tabs waiting on a ceremony
 * abort theirs, so only one tab asks for the security key at a time.
 *
 * The returned signal aborts with `WebAuthnMovedToOtherTabError` when another
 * tab claims the prompt, or when the optional parent signal aborts. Call
 * `release` once the ceremony ends.
 */
export function claimWebAuthnPrompt(parentSignal?: AbortSignal) {
  const controller = new AbortController();
  const broadcastChannel = getChannel();

  // A BroadcastChannel does not receive its own messages, so this reaches
  // only other tabs.
  broadcastChannel?.postMessage({type: 'claim'});

  function handleMessage(event: MessageEvent) {
    if (event.data?.type === 'claim') {
      controller.abort(new WebAuthnMovedToOtherTabError());
    }
  }

  function handleParentAbort() {
    controller.abort(parentSignal?.reason);
  }

  broadcastChannel?.addEventListener('message', handleMessage);
  parentSignal?.addEventListener('abort', handleParentAbort);
  if (parentSignal?.aborted) {
    handleParentAbort();
  }

  function release() {
    broadcastChannel?.removeEventListener('message', handleMessage);
    parentSignal?.removeEventListener('abort', handleParentAbort);
  }

  return {signal: controller.signal, release};
}
