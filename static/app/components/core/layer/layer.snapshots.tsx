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

function TopLayerBox({name}: {name: string}) {
  return (
    <div
      data-stack={name}
      popover="manual"
      style={{inset: 0, margin: 0, width: 100, height: 100, border: 0}}
    />
  );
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
          <TopLayerBox name="tooltip" />
        </Surface>
        <Surface name="nav">
          <LegacyBox name="legacy" zIndex={MAX_Z_INDEX} />
        </Surface>
      </Root>,
      page =>
        page
          .locator('[data-stack="tooltip"]')
          .evaluate(el => (el as HTMLElement).showPopover())
    );

    expect(order).toEqual(['tooltip', 'legacy', 'nav', 'content']);
  });

  it('stacks the top layer in the order it opens', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="content" />
        <dialog
          data-stack="modal"
          style={{inset: 0, margin: 0, width: 150, height: 150, padding: 0, border: 0}}
        >
          <TopLayerBox name="tooltip" />
        </dialog>
      </Root>,
      async page => {
        await page
          .locator('[data-stack="modal"]')
          .evaluate(el => (el as HTMLDialogElement).showModal());
        await page
          .locator('[data-stack="tooltip"]')
          .evaluate(el => (el as HTMLElement).showPopover());
      }
    );

    expect(order.slice(0, 2)).toEqual(['tooltip', 'modal']);
  });
});
