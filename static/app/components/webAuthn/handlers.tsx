import {decode} from 'cbor2';

import type {ChallengeData} from 'sentry/types/auth';

import {claimWebAuthnPrompt, WebAuthnMovedToOtherTabError} from './tabHandoff';

function base64urlToUint8(baseurl64String: string): Uint8Array {
  const padding = '=='.slice(0, (4 - (baseurl64String.length % 4)) % 4);
  const base64 = baseurl64String.replace(/-/g, '+').replace(/_/g, '/') + padding;
  return Uint8Array.from(atob(base64), c => c.charCodeAt(0));
}

function bufferToBase64url(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  const base64 = btoa(binary);
  return base64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=/g, '');
}

function isPublicKeyCredential(c: Credential | null): c is PublicKeyCredential {
  return c?.type === 'public-key';
}

// XXX(epurkhiser): We're using the `in` operator here instead of
// `Object.hasOwn` or `instanceof` because in Chrome these come back as
// concrete objects of the two discriminate types, however in FireFox these
// come back as plain objects. The `in` operator is the only operator that
// correctly validates that the properties exist in both types of objects.

function isAttestation(r: AuthenticatorResponse): r is AuthenticatorAttestationResponse {
  return 'attestationObject' in r;
}

function isAssertion(r: AuthenticatorResponse): r is AuthenticatorAssertionResponse {
  return 'authenticatorData' in r;
}

/**
 * Register a new credential using WebAuthn (FIDO2) and return its attestation data.
 */
export async function handleEnroll(challengeData: ChallengeData) {
  if (!challengeData.webAuthnRegisterData) {
    return null;
  }

  const binaryChallenge = base64urlToUint8(challengeData.webAuthnRegisterData);
  const {publicKey}: CredentialCreationOptions = decode(binaryChallenge);
  const credential = await navigator.credentials.create({publicKey});

  if (!isPublicKeyCredential(credential)) {
    return null;
  }

  if (!isAttestation(credential.response)) {
    return null;
  }

  const authenticatorData = {
    id: credential.id,
    type: credential.type,
    rawId: bufferToBase64url(credential.rawId),
    response: {
      attestationObject: bufferToBase64url(credential.response.attestationObject),
      clientDataJSON: bufferToBase64url(credential.response.clientDataJSON),
    },
  };

  return JSON.stringify(authenticatorData);
}

/**
 * Perform a WebAuthn assertion (login) using an existing credential.
 *
 * Throws `WebAuthnMovedToOtherTabError` when another tab starts its own
 * assertion before this one finishes.
 */
export async function handleSign(
  challengeData: Pick<ChallengeData, 'webAuthnAuthenticationData'>,
  signal?: AbortSignal
) {
  if (!challengeData.webAuthnAuthenticationData) {
    return null;
  }
  const binaryChallenge = base64urlToUint8(challengeData.webAuthnAuthenticationData);
  const options = decode<PublicKeyCredentialRequestOptions>(binaryChallenge);
  const prompt = claimWebAuthnPrompt(signal);

  let credential: Credential | null;
  try {
    credential = await navigator.credentials.get({
      publicKey: options,
      signal: prompt.signal,
    });
  } catch (error) {
    // Browsers that predate abort reasons reject with a generic AbortError.
    if (prompt.signal.reason instanceof WebAuthnMovedToOtherTabError) {
      throw prompt.signal.reason;
    }
    throw error;
  } finally {
    prompt.release();
  }

  if (!isPublicKeyCredential(credential)) {
    return null;
  }

  if (!isAssertion(credential.response)) {
    return null;
  }
  const authenticatorData = {
    keyHandle: credential.id,
    clientData: bufferToBase64url(credential.response.clientDataJSON),
    signatureData: bufferToBase64url(credential.response.signature),
    authenticatorData: bufferToBase64url(credential.response.authenticatorData),
  };

  return JSON.stringify(authenticatorData);
}
