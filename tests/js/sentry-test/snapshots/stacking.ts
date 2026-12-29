import type {ReactElement} from 'react';

import {openRenderedPage} from './snapshot';
import {renderWithSnapshotTheme} from './snapshotThemeProvider';

/**
 * Renders `element` in Chromium so a test can check which elements paint on
 * top, which screenshots only show when the overlap happens to be visible.
 * Mark elements to check with `data-stack="name"`.
 */
export async function openStackingPage(
  element: ReactElement,
  viewport: {height: number; width: number} = {width: 400, height: 300}
) {
  const {context, page} = await openRenderedPage(
    renderWithSnapshotTheme('light', element),
    {theme: 'light', viewport}
  );

  return {
    page,
    close: () => context.close(),
    /**
     * Returns the `data-stack` names of the elements at a viewport point,
     * topmost first.
     */
    stackAt: (x: number, y: number) =>
      page.evaluate(
        ([px, py]) =>
          document
            .elementsFromPoint(px, py)
            .flatMap(el =>
              el instanceof HTMLElement && el.dataset.stack ? [el.dataset.stack] : []
            ),
        [x, y] as const
      ),
    /**
     * Returns the `data-stack` names of the open popovers and dialogs, in DOM
     * order.
     */
    openOverlays: () =>
      page.evaluate(() =>
        Array.from(
          document.querySelectorAll<HTMLElement>(':popover-open, dialog[open]')
        ).flatMap(el => (el.dataset.stack ? [el.dataset.stack] : []))
      ),
  };
}
