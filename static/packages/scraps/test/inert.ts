/** jsdom does not enforce inert, so look for an inert ancestor instead. */
export function isInert(element: Element) {
  return element.closest('[inert]') !== null;
}
