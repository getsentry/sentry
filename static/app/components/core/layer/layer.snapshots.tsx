import type * as React from 'react';

import {openStackingPage} from 'sentry-test/snapshots/stacking';

import {Layer} from '@sentry/scraps/layer';

const MAX_Z_INDEX = 2147483647;

const fill: React.CSSProperties = {position: 'absolute', inset: 0};

function Surface({
  name,
  raised,
  children,
}: {
  name: string;
  children?: React.ReactNode;
  raised?: boolean;
}) {
  return (
    <Layer raised={raised}>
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

  it('raises a Layer above its siblings but not above its parent’s siblings', async () => {
    const order = await stackingOrder(
      <Root>
        <Surface name="page">
          <Surface name="header" raised />
          <Surface name="row" />
        </Surface>
        <Surface name="drawer" />
      </Root>
    );

    expect(order).toEqual(['drawer', 'header', 'row', 'page']);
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
