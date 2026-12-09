// Kept apart from ./marked so link checks do not pull in the markdown parser.

const SAFE_LINK_PATTERN = /^(https?:|mailto:)/i;
// Browsers read `/\host` as `//host`, so a backslash after the leading slash makes the path external.
const INTERNAL_PATH_PATTERN = /^\/[^/\\]/;
// Browsers drop tabs and newlines from URLs, so `/\t/host` also navigates like `//host`.
const URL_IGNORED_CHARACTERS = /[\t\n\r]/g;

export function isSafeHref(href: string): boolean {
  try {
    return SAFE_LINK_PATTERN.test(decodeURIComponent(unescape(href)));
  } catch {
    return false;
  }
}

export function isInternalHref(href: string): boolean {
  try {
    const decoded = decodeURIComponent(unescape(href)).replace(
      URL_IGNORED_CHARACTERS,
      ''
    );
    return INTERNAL_PATH_PATTERN.test(decoded);
  } catch {
    return false;
  }
}
