/**
 * Find the page regions wrapped by each mounted `<AnalyticsArea>`.
 *
 * While Analytics XRay Mode is on, AnalyticsArea renders a start and an end
 * `<template>` marker as siblings of its children. A Range between the two
 * covers exactly the area's own DOM: portaled content such as open menus and
 * tooltips lives elsewhere in the document, so it never stretches the box.
 */

export interface AreaRegion {
  name: string;
  rect: DOMRect;
}

export function isInViewport(rect: DOMRect) {
  if (rect.width === 0 && rect.height === 0) {
    return false;
  }
  return rect.bottom >= 0 && rect.top <= window.innerHeight;
}

export function scanAnalyticsAreas(): AreaRegion[] {
  const ends = new Map<string, Element>();
  for (const end of document.querySelectorAll('template[data-analytics-area-end]')) {
    const id = end.getAttribute('data-analytics-area-end');
    if (id) {
      ends.set(id, end);
    }
  }

  // Nested areas often wrap the same nodes; keep the most specific name,
  // which is the longest because nested names append to the parent's.
  const byRect = new Map<string, AreaRegion>();
  for (const start of document.querySelectorAll('template[data-analytics-area-start]')) {
    const name = start.getAttribute('data-analytics-area-start');
    const end = ends.get(start.getAttribute('data-analytics-area-id') ?? '');
    if (!name || !end || end.parentNode !== start.parentNode) {
      continue;
    }
    const range = document.createRange();
    range.setStartAfter(start);
    range.setEndBefore(end);
    const rect = range.getBoundingClientRect();
    if (!isInViewport(rect)) {
      continue;
    }
    const key = [rect.top, rect.left, rect.width, rect.height].map(Math.round).join();
    const existing = byRect.get(key);
    if (!existing || name.length > existing.name.length) {
      byRect.set(key, {name, rect});
    }
  }
  return [...byRect.values()];
}
