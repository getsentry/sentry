/**
 * Finds Sentry auth tokens in a file and hashes them in the browser, so the
 * plaintext never leaves this page. The server matches tokens by these hashes.
 */

export type HashedToken = {hashes: string[]; type: string};

const USER_PREFIX = 'sntryu_';
const PREFIXED_TOKEN = /sntry[suaim]_[\w+/=-]+/g;
// Personal tokens created before prefixes are 64 hex characters.
const LEGACY_TOKEN = /\b[0-9a-f]{64}\b/g;

async function sha256(value: string): Promise<string> {
  const digest = await window.crypto.subtle.digest(
    'SHA-256',
    new TextEncoder().encode(value)
  );
  return Array.from(new Uint8Array(digest), byte =>
    byte.toString(16).padStart(2, '0')
  ).join('');
}

/**
 * Every token in `text`, deduplicated. A personal token is sent as the hashes
 * of both its forms, with and without the `sntryu_` prefix, since either may be
 * the one that was issued.
 */
export async function hashTokens(text: string): Promise<HashedToken[]> {
  const prefixed = text.match(PREFIXED_TOKEN) ?? [];
  // Prefixed tokens are removed first so their hex parts aren't read as legacy tokens.
  const legacy = text.replace(PREFIXED_TOKEN, ' ').match(LEGACY_TOKEN) ?? [];

  const tokens = new Map<string, HashedToken>();
  for (const token of [...prefixed, ...legacy]) {
    const type = token.startsWith('sntry')
      ? token.slice(0, USER_PREFIX.length)
      : USER_PREFIX;
    const unprefixed = token.startsWith(USER_PREFIX)
      ? token.slice(USER_PREFIX.length)
      : token;
    const forms = type === USER_PREFIX ? [unprefixed, USER_PREFIX + unprefixed] : [token];
    const hashes = (await Promise.all(forms.map(sha256))).sort();
    tokens.set(`${type} ${hashes.join(' ')}`, {type, hashes});
  }
  return [...tokens.values()];
}
