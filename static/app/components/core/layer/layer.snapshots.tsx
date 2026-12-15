import type * as React from 'react';
import styled from '@emotion/styled';

import {openStackingPage} from 'sentry-test/snapshots/stacking';

import {Layer, type LayerElevation} from '@sentry/scraps/layer';
import {Surface as ScrapsSurface} from '@sentry/scraps/layout';

const MAX_Z_INDEX = 2147483647;

const StickyHeader = styled('div')`
  position: sticky;
  top: 0;
`;

const fill: React.CSSProperties = {position: 'absolute', inset: 0};

function Surface({
  name,
  elevation,
  children,
}: {
  name: string;
  children?: React.ReactNode;
  elevation?: LayerElevation;
}) {
  return (
    <Layer elevation={elevation}>
      {props => (
        <div {...props} data-stack={name} style={fill}>
          {children}
        </div>
      )}
    </Layer>
  );
}

function LegacyBox({name, zIndex}: {name: string; zIndex: number}) {
  return <div data-stack={name} style={{...fill, zIndex}} />;
}

const overlayBox = (at: number): React.CSSProperties => ({
  position: 'fixed',
  inset: 'auto',
  left: at,
  top: at,
  width: 150,
  height: 150,
  maxWidth: 'none',
  maxHeight: 'none',
  margin: 0,
  padding: 0,
  border: 0,
});

function Popover({
  name,
  at = 0,
  mode = 'auto',
  children,
}: {
  name: string;
  at?: number;
  children?: React.ReactNode;
  mode?: 'auto' | 'hint' | 'manual';
}) {
  return (
    <div id={name} data-stack={name} popover={mode} style={overlayBox(at)}>
      {children}
    </div>
  );
}

function Modal({name, children}: {name: string; children?: React.ReactNode}) {
  return (
    <dialog id={name} data-stack={name} style={overlayBox(0)}>
      {children}
    </dialog>
  );
}

/**
 * A 40px button in the top-left corner of the overlay it is in, standing in for
 * a menu item or other trigger.
 */
function Item({id, opens}: {id: string; opens?: string}) {
  return (
    <button
      id={id}
      popoverTarget={opens}
      style={{position: 'absolute', left: 0, top: 0, width: 40, height: 40}}
    />
  );
}

type StackingPage = Awaited<ReturnType<typeof openStackingPage>>;

/**
 * Opens a popover the way an overlay component does. A `source` makes it a child
 * of the overlay that `source` is in, even when it renders elsewhere.
 */
function showPopover(page: StackingPage['page'], name: string, source?: string) {
  return page.locator(`#${name}`).evaluate((el: HTMLElement, sourceId) => {
    const sourceElement = sourceId ? document.getElementById(sourceId) : null;
    el.showPopover(sourceElement ? {source: sourceElement} : undefined);
  }, source);
}

function showModal(page: StackingPage['page'], name: string) {
  return page.locator(`#${name}`).evaluate((el: HTMLDialogElement) => el.showModal());
}

async function withStackingPage(
  element: React.ReactElement,
  run: (stacking: StackingPage) => Promise<void>
) {
  const stacking = await openStackingPage(element);
  try {
    await run(stacking);
  } finally {
    await stacking.close();
  }
}

function Root({children}: {children: React.ReactNode}) {
  return <div style={{position: 'relative', width: 200, height: 200}}>{children}</div>;
}

async function stackingOrder(
  element: React.ReactElement,
  open?: (page: Awaited<ReturnType<typeof openStackingPage>>['page']) => Promise<void>
) {
  const {page, close, stackAt} = await openStackingPage(element);
  try {
    await open?.(page);
    return await stackAt(50, 50);
  } finally {
    await close();
  }
}

describe('Layer stacking', () => {
  it('lets a descendant z-index escape without a Layer', async () => {
    const order = await stackingOrder(
      <Root>
        <div data-stack="content" style={fill}>
          <LegacyBox name="legacy" zIndex={MAX_Z_INDEX} />
        </div>
        <Surface name="nav" />
      </Root>
    );

    expect(order).toEqual(['legacy', 'nav', 'content']);
  });

  it('paints sibling Layers in DOM order, whatever z-index they contain', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="content">
          <LegacyBox name="legacy" zIndex={MAX_Z_INDEX} />
        </Surface>
        <Surface name="nav" />
      </Root>
    );

    expect(order).toEqual(['nav', 'legacy', 'content']);
  });

  it('elevates a Layer above its siblings but not above its parent’s siblings', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="page">
          <Surface name="header" elevation="low" />
          <Surface name="row" />
        </Surface>
        <Surface name="drawer" />
      </Root>
    );

    expect(order).toEqual(['drawer', 'header', 'row', 'page']);
  });

  it('orders elevated siblings by elevation, whatever their DOM order', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="page">
          <Surface name="popover" elevation="high" />
          <Surface name="card" elevation="low" />
          <Surface name="row" />
        </Surface>
      </Root>
    );

    expect(order).toEqual(['popover', 'card', 'row', 'page']);
  });

  it('positions an elevated Layer that has no position of its own', async () => {
    const order = await stackingOrder(
      <Root>
        <Layer>
          {props => (
            <div {...props} data-stack="page" style={fill}>
              <Layer elevation="low">
                {elevatedProps => (
                  <div {...elevatedProps} data-stack="header" style={{height: 100}} />
                )}
              </Layer>
              <div data-stack="row" style={{...fill, top: 0, height: 100}} />
            </div>
          )}
        </Layer>
      </Root>
    );

    expect(order).toEqual(['header', 'row', 'page']);
  });

  it('keeps the position an elevated element sets itself', async () => {
    const {page, close} = await openStackingPage(
      <Root>
        <Layer elevation="low">
          {props => <StickyHeader {...props} data-stack="header" />}
        </Layer>
      </Root>
    );
    try {
      const position = await page
        .locator('[data-stack="header"]')
        .evaluate(el => getComputedStyle(el).position);
      expect(position).toBe('sticky');
    } finally {
      await close();
    }
  });

  it('sets the shadow of overlay Surfaces inside an elevated Layer', async () => {
    const {page, close} = await openStackingPage(
      <Layer elevation="high">
        <Layer>
          <ScrapsSurface variant="overlay" data-stack="inherited">
            Inherited
          </ScrapsSurface>
        </Layer>
        <ScrapsSurface variant="overlay" elevation="high" data-stack="high">
          High
        </ScrapsSurface>
        <ScrapsSurface variant="overlay" elevation="low" data-stack="low">
          Low
        </ScrapsSurface>
      </Layer>
    );
    try {
      const shadowOf = (name: string) =>
        page
          .locator(`[data-stack="${name}"]`)
          .evaluate(el => getComputedStyle(el).boxShadow);
      const [inherited, high, low] = await Promise.all(
        ['inherited', 'high', 'low'].map(shadowOf)
      );
      expect(inherited).toBe(high);
      expect(low).not.toBe(high);
    } finally {
      await close();
    }
  });

  it('paints the top layer above every Layer', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="content">
          <Popover name="tooltip" mode="manual" />
        </Surface>
        <Surface name="nav">
          <LegacyBox name="legacy" zIndex={MAX_Z_INDEX} />
        </Surface>
      </Root>,
      page => showPopover(page, 'tooltip')
    );

    expect(order).toEqual(['tooltip', 'legacy', 'nav', 'content']);
  });
});

describe('Nested overlays', () => {
  it('stacks a submenu above the menu it opens from and keeps both open', async () => {
    await withStackingPage(
      <div>
        <button
          id="open-menu"
          popoverTarget="menu"
          style={{position: 'fixed', left: 300, top: 200, width: 40, height: 40}}
        />
        <Popover name="menu">
          <Item id="open-submenu" opens="submenu" />
        </Popover>
        <Popover name="submenu" at={50} />
      </div>,
      async ({page, stackAt, openOverlays}) => {
        await page.locator('#open-menu').click();
        await page.locator('#open-submenu').click();
        expect(await stackAt(100, 100)).toEqual(['submenu', 'menu']);

        await page.mouse.click(180, 180);
        expect(await openOverlays()).toEqual(['menu', 'submenu']);
      }
    );
  });

  it('keeps the parent open only when a portaled child names its source', async () => {
    await withStackingPage(
      <div>
        <Popover name="menu">
          <Item id="item" />
        </Popover>
        <Popover name="submenu" at={50} />
      </div>,
      async ({page, openOverlays}) => {
        await showPopover(page, 'menu');
        await showPopover(page, 'submenu', 'item');
        expect(await openOverlays()).toEqual(['menu', 'submenu']);

        await page.keyboard.press('Escape');
        await page.keyboard.press('Escape');
        await showPopover(page, 'menu');
        await showPopover(page, 'submenu');
        expect(await openOverlays()).toEqual(['submenu']);
      }
    );
  });

  it('closes nested overlays from the inside out', async () => {
    await withStackingPage(
      <div>
        <Popover name="menu">
          <Item id="item" />
        </Popover>
        <Popover name="submenu" at={50} />
      </div>,
      async ({page, openOverlays}) => {
        await showPopover(page, 'menu');
        await showPopover(page, 'submenu', 'item');
        await page.keyboard.press('Escape');
        expect(await openOverlays()).toEqual(['menu']);
        await page.keyboard.press('Escape');
        expect(await openOverlays()).toEqual([]);

        await showPopover(page, 'menu');
        await showPopover(page, 'submenu', 'item');
        await page.locator('#menu').evaluate((el: HTMLElement) => el.hidePopover());
        expect(await openOverlays()).toEqual([]);
      }
    );
  });

  it('stacks a tooltip above the menu without closing it', async () => {
    await withStackingPage(
      <div>
        <Popover name="menu">
          <Item id="item" />
        </Popover>
        <Popover name="tooltip" mode="hint" at={50} />
      </div>,
      async ({page, stackAt, openOverlays}) => {
        await showPopover(page, 'menu');
        await showPopover(page, 'tooltip', 'item');
        expect(await openOverlays()).toEqual(['menu', 'tooltip']);
        expect(await stackAt(100, 100)).toEqual(['tooltip', 'menu']);
      }
    );
  });

  it('closes a menu when one of its items opens a modal', async () => {
    await withStackingPage(
      <div>
        <Popover name="menu">
          <Item id="item" />
        </Popover>
        <Modal name="modal" />
      </div>,
      async ({page, stackAt, openOverlays}) => {
        await showPopover(page, 'menu');
        await showModal(page, 'modal');
        expect(await openOverlays()).toEqual(['modal']);
        expect(await stackAt(100, 100)).toEqual(['modal']);
      }
    );
  });

  it('stacks an overlay opened from a modal above it when it renders inside the modal', async () => {
    await withStackingPage(
      <Modal name="modal">
        <Item id="item" />
        <Popover name="dropdown" at={50} />
      </Modal>,
      async ({page, stackAt, openOverlays}) => {
        await showModal(page, 'modal');
        await showPopover(page, 'dropdown', 'item');
        expect(await stackAt(100, 100)).toEqual(['dropdown', 'modal']);

        await page.mouse.click(180, 180);
        expect(await openOverlays()).toEqual(['modal', 'dropdown']);
        await page.keyboard.press('Escape');
        expect(await openOverlays()).toEqual(['modal']);
      }
    );
  });

  it('makes an overlay opened from a modal inert when it renders outside the modal', async () => {
    await withStackingPage(
      <div>
        <Modal name="modal">
          <Item id="item" />
        </Modal>
        <Popover name="dropdown" at={50} />
      </div>,
      async ({page, stackAt, openOverlays}) => {
        await showModal(page, 'modal');
        await showPopover(page, 'dropdown', 'item');
        expect(await openOverlays()).toEqual(['modal', 'dropdown']);
        expect(await stackAt(100, 100)).toEqual(['modal']);

        await page.mouse.click(180, 180);
        expect(await openOverlays()).toEqual(['modal']);
      }
    );
  });
});
