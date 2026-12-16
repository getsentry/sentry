import type * as React from 'react';
import styled from '@emotion/styled';

import {openStackingPage} from 'sentry-test/snapshots/stacking';

import {
  Layer,
  type Interactive,
  type LayerElevation,
  type LayerPlacement,
} from '@sentry/scraps/layer';
import {Stack, Surface as ScrapsSurface} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

const MAX_Z_INDEX = 2147483647;

const StickyHeader = styled('div')`
  position: sticky;
  top: 0;
`;

const fill: React.CSSProperties = {position: 'absolute', inset: 0};

function Surface({
  name,
  elevation,
  placement,
  children,
}: {
  name: string;
  children?: React.ReactNode;
  elevation?: LayerElevation;
  placement?: Interactive<LayerPlacement>;
}) {
  return (
    <Layer elevation={elevation} placement={placement}>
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

function Modal({
  name,
  at = 0,
  children,
}: {
  name: string;
  at?: number;
  children?: React.ReactNode;
}) {
  return (
    <dialog id={name} data-stack={name} style={overlayBox(at)}>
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

/** A 120px-wide box at `left` that overlaps one placed 80px after it. */
const overlapping = (left: number): React.CSSProperties => ({
  position: 'absolute',
  left,
  top: 0,
  width: 120,
  height: 40,
  margin: 0,
  padding: 0,
  border: 0,
});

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

  it('raises a Layer above its siblings but not above its parent’s siblings', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="page">
          <Surface name="header" placement="raised" />
          <Surface name="row" />
        </Surface>
        <Surface name="drawer" />
      </Root>
    );

    expect(order).toEqual(['drawer', 'header', 'row', 'page']);
  });

  it('orders raised siblings by elevation, whatever their DOM order', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="page">
          <Surface name="popover" placement="raised" elevation="high" />
          <Surface name="card" placement="raised" elevation="low" />
          <Surface name="row" />
        </Surface>
      </Root>
    );

    expect(order).toEqual(['popover', 'card', 'row', 'page']);
  });

  it('paints a behind Layer under its parent’s content but above its parent', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="previous" />
        <Surface name="card">
          <Surface name="decoration" placement="behind" />
          <div data-stack="content" style={fill} />
        </Surface>
      </Root>
    );

    expect(order).toEqual(['content', 'decoration', 'card', 'previous']);
  });

  it('raises a Layer while it is hovered', async () => {
    await withStackingPage(
      <Root>
        <Layer placement={{hover: 'raised'}}>
          {props => <div {...props} data-stack="first" style={overlapping(0)} />}
        </Layer>
        <Layer>
          {props => <div {...props} data-stack="second" style={overlapping(80)} />}
        </Layer>
      </Root>,
      async ({page, stackAt}) => {
        await page.mouse.move(300, 250);
        expect(await stackAt(100, 20)).toEqual(['second', 'first']);
        await page.mouse.move(40, 20);
        expect(await stackAt(100, 20)).toEqual(['first', 'second']);
      }
    );
  });

  it('raises a Layer while it has keyboard focus', async () => {
    await withStackingPage(
      <Root>
        <Layer placement={{focusVisible: 'raised'}}>
          {props => <button {...props} data-stack="first" style={overlapping(0)} />}
        </Layer>
        <Layer>
          {props => <button {...props} data-stack="second" style={overlapping(80)} />}
        </Layer>
      </Root>,
      async ({page, stackAt}) => {
        expect(await stackAt(100, 20)).toEqual(['second', 'first']);
        await page.keyboard.press('Tab');
        expect(await stackAt(100, 20)).toEqual(['first', 'second']);
      }
    );
  });

  it('positions a raised Layer that has no position of its own', async () => {
    const order = await stackingOrder(
      <Root>
        <Layer>
          {props => (
            <div {...props} data-stack="page" style={fill}>
              <Layer placement="raised">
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

  it('keeps the position a raised element sets itself', async () => {
    const {page, close} = await openStackingPage(
      <Root>
        <Layer placement="raised">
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

  it('sets the shadow of overlay Surfaces from the Layer’s elevation', async () => {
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

/**
 * Each test reduces z-index bugs fixed by hand in the past, listed by PR, to
 * the stacking that caused them, and checks the Layer and top-layer model
 * handles it without a z-index.
 */
describe('Past z-index bugs', () => {
  // #127980, #127198, #124414, #124474, #128355, #122754, #134581, #90102, #71679
  it('paints a menu above later siblings of its z-indexed wrapper', async () => {
    const order = await stackingOrder(
      <Root>
        <div style={{position: 'relative', zIndex: 1}}>
          <Item id="trigger" />
          <Popover name="menu" at={20} />
        </div>
        <LegacyBox name="card" zIndex={2} />
        <Surface name="sticky-header" placement="raised" elevation="high" />
      </Root>,
      page => showPopover(page, 'menu', 'trigger')
    );

    expect(order).toEqual(['menu', 'sticky-header', 'card']);
  });

  // #131068, #114604, #86826, #86893, EXP-1466, DE-1856
  it('shows a menu outside the scroll container and transformed row around it', async () => {
    await withStackingPage(
      <div
        data-stack="table"
        style={{position: 'relative', overflow: 'auto', width: 100, height: 100}}
      >
        <div style={{position: 'relative', transform: 'translateX(0)'}}>
          <Item id="row-action" />
          <div
            data-stack="inline-menu"
            style={{
              position: 'fixed',
              left: 50,
              top: 50,
              width: 150,
              height: 150,
              zIndex: MAX_Z_INDEX,
            }}
          />
          <Popover name="menu" at={50} />
        </div>
      </div>,
      async ({page, stackAt}) => {
        await showPopover(page, 'menu', 'row-action');
        expect(await stackAt(180, 180)).toEqual(['menu']);
      }
    );
  });

  // #121370, #120414, #132341, #118460
  it('keeps positioned row content under a raised sticky header', async () => {
    await withStackingPage(
      <div id="scroller" style={{overflow: 'auto', width: 200, height: 200}}>
        <Layer placement="raised">
          {props => <StickyHeader {...props} data-stack="header" style={{height: 40}} />}
        </Layer>
        <Layer>
          {props => (
            <div {...props} data-stack="row" style={{height: 400}}>
              <button
                data-stack="button"
                style={{display: 'block', width: 100, height: 100}}
              />
              <div
                data-stack="label"
                style={{position: 'relative', zIndex: 5, height: 100}}
              />
            </div>
          )}
        </Layer>
      </div>,
      async ({page, stackAt}) => {
        const scrollTo = (top: number) =>
          page.locator('#scroller').evaluate((el, y) => el.scrollTo(0, y), top);

        await scrollTo(60);
        expect(await stackAt(20, 20)).toEqual(['header', 'button', 'row']);
        await scrollTo(160);
        expect(await stackAt(20, 20)).toEqual(['header', 'label', 'row']);
      }
    );
  });

  // #133406, #133397, #129148, #133468
  it('keeps overlays from an isolated app region above the shell when they use the top layer', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="content">
          <div
            data-stack="inline-panel"
            style={{position: 'fixed', inset: 0, width: 150, height: 150, zIndex: 9999}}
          />
          <Popover name="panel" mode="manual" />
        </Surface>
        <Surface name="header" placement="raised" />
      </Root>,
      page => showPopover(page, 'panel')
    );

    expect(order).toEqual(['panel', 'header', 'inline-panel', 'content']);
  });

  // #92265
  it('opens a drawer from a modal above it and keeps both open', async () => {
    await withStackingPage(
      <div>
        <Modal name="modal">
          <Item id="open-drawer" />
        </Modal>
        <Modal name="drawer" at={50} />
      </div>,
      async ({page, stackAt, openOverlays}) => {
        await showModal(page, 'modal');
        await showModal(page, 'drawer');
        expect(await stackAt(100, 100)).toEqual(['drawer']);

        await page.mouse.click(180, 180);
        expect(await openOverlays()).toEqual(['modal', 'drawer']);
        await page.keyboard.press('Escape');
        expect(await openOverlays()).toEqual(['modal']);
      }
    );
  });

  // #114488, #114574, #59136
  it('keeps a passive drawer open under the tooltips and modals opened after it', async () => {
    await withStackingPage(
      <div>
        <Popover name="drawer" mode="manual" at={50} />
        <button
          id="nav-item"
          style={{position: 'fixed', left: 0, top: 0, width: 40, height: 40}}
        />
        <Popover name="tooltip" mode="hint" at={100} />
        <Modal name="command-palette" />
      </div>,
      async ({page, stackAt, openOverlays}) => {
        await showPopover(page, 'drawer');
        await showPopover(page, 'tooltip', 'nav-item');
        expect(await stackAt(120, 120)).toEqual(['tooltip', 'drawer']);

        await showModal(page, 'command-palette');
        expect(await openOverlays()).toEqual(['drawer', 'command-palette']);
        expect(await stackAt(100, 100)).toEqual(['command-palette']);
      }
    );
  });

  // appendToBody chart tooltips, such as the one #84107 moved above the widget
  // builder, and anything else portaled to document.body
  it('leaves an overlay portaled to the body under an open modal', async () => {
    await withStackingPage(
      <div>
        <Modal name="widget-viewer" />
        <div
          data-stack="chart-tooltip"
          style={{
            position: 'fixed',
            left: 50,
            top: 50,
            width: 50,
            height: 50,
            zIndex: MAX_Z_INDEX,
          }}
        />
      </div>,
      async ({page, stackAt}) => {
        await showModal(page, 'widget-viewer');
        expect(await stackAt(75, 75)).toEqual(['widget-viewer']);
      }
    );
  });
});

const BackdropDialog = styled('dialog')<{at: number}>`
  position: fixed;
  inset: auto;
  left: ${p => p.at}px;
  top: ${p => p.at}px;
  width: 200px;
  height: 120px;
  margin: 0;
  padding: 0;
  border: 0;
  outline: none;
  background: transparent;

  &::backdrop {
    background: ${p => p.theme.tokens.background.backdrop};
  }
`;

function StackedModalsPage() {
  return (
    <Stack gap="md" padding="xl" style={{height: 300}}>
      {['Issues', 'Traces', 'Dashboards', 'Releases'].map(page => (
        <Text key={page}>{page}</Text>
      ))}
      <BackdropDialog id="modal" at={40}>
        <ScrapsSurface variant="overlay" padding="lg" height="100%">
          <Text>Modal</Text>
        </ScrapsSurface>
      </BackdropDialog>
      <BackdropDialog id="sheet" at={140}>
        <ScrapsSurface variant="overlay" padding="lg" height="100%">
          <Text>Opened from the modal</Text>
        </ScrapsSurface>
      </BackdropDialog>
    </Stack>
  );
}

// #133399 dims the page once however many overlays are open. Every modal
// <dialog> paints its own ::backdrop, so the <dialog> move has to keep that.
describe('Modal backdrops', () => {
  const viewport = {width: 400, height: 300};

  it.snapshot('one modal', () => <StackedModalsPage />, {
    viewport,
    interaction: {open: ['#modal']},
  });

  it.snapshot('modal opened from a modal', () => <StackedModalsPage />, {
    viewport,
    interaction: {open: ['#modal', '#sheet']},
  });
});
