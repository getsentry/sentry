import {Fragment, type ComponentType} from 'react';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SEER_EMBED_ICONS} from 'sentry/components/seer/markdown/embeds/embedIcons';
import {
  type SeerSelectionItemType,
  useSeerSelectionContext,
} from 'sentry/views/seerExplorer/contexts/seerSelection';
import * as seerExplorerUtils from 'sentry/views/seerExplorer/utils';

import {SeerSelectionToggle} from './seerSelectionToggle';

interface Selection {
  count: number;
  itemType: SeerSelectionItemType;
  /** "Select all matching", with this many matching rows. */
  allMatching?: number;
}

const toSummary = (row: {id: string}) => row;

/** Stands in for a table that registers its selection. */
function Publisher({selection}: {selection: Selection | null}) {
  const rows = Array.from({length: selection?.count ?? 0}, (_, i) => ({id: String(i)}));
  useSeerSelectionContext({
    itemType: selection?.itemType ?? 'issue',
    rows,
    selectedIds: rows.map(row => row.id),
    allSelected: selection?.allMatching !== undefined,
    total: selection?.allMatching,
    toSummary,
  });
  return null;
}

/** The SVG path an icon draws, to tell which icon the pill shows. */
function iconPath(Icon: ComponentType<SVGIconProps>) {
  const {unmount} = render(
    <span data-test-id="expected-icon">
      <Icon />
    </span>
  );
  const path = screen
    .getByTestId('expected-icon')
    .querySelector('path')
    ?.getAttribute('d');
  unmount();
  return path;
}

function shownIconPath(toggle: HTMLElement) {
  return toggle.querySelector('path')?.getAttribute('d');
}

function crossOut(toggle: HTMLElement) {
  return toggle.querySelector('[data-test-id="cross-out"]');
}

const ONE_ISSUE: Selection = {itemType: 'issue', count: 1};
const THREE_ISSUES: Selection = {itemType: 'issue', count: 3};
const ONE_REPLAY: Selection = {itemType: 'replay', count: 1};
const TWO_REPLAYS: Selection = {itemType: 'replay', count: 2};
const ONE_MONITOR: Selection = {itemType: 'monitor', count: 1};
const FOUR_ALERTS: Selection = {itemType: 'alert', count: 4};

describe('SeerSelectionToggle', () => {
  beforeEach(() => {
    jest.spyOn(seerExplorerUtils, 'usePageRouteString').mockReturnValue('/issues/');
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('renders nothing on a page whose page context leaves the selection out', () => {
    jest
      .spyOn(seerExplorerUtils, 'usePageRouteString')
      .mockReturnValue('/settings/account/details/');
    render(
      <Fragment>
        <Publisher selection={THREE_ISSUES} />
        <SeerSelectionToggle />
      </Fragment>
    );

    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('renders nothing without a selection', () => {
    render(
      <Fragment>
        <Publisher selection={null} />
        <SeerSelectionToggle />
      </Fragment>
    );

    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it.each([
    [ONE_ISSUE, '1 issue'],
    [THREE_ISSUES, '3 issues'],
    [ONE_REPLAY, '1 replay'],
    [TWO_REPLAYS, '2 replays'],
    [ONE_MONITOR, '1 monitor'],
    [FOUR_ALERTS, '4 alerts'],
  ])('labels the selection with its count and type', async (selection, label) => {
    render(
      <Fragment>
        <Publisher selection={selection} />
        <SeerSelectionToggle />
      </Fragment>
    );

    const toggle = await screen.findByRole('button', {
      name: `Include ${label} in context`,
    });
    expect(toggle).toHaveTextContent(label);
    expect(shownIconPath(toggle)).toBe(iconPath(SEER_EMBED_ICONS[selection.itemType]));
  });

  it.each([
    [
      {itemType: 'issue', count: 25, allMatching: 120},
      'All issues',
      'all 120 matching issues',
    ],
    [
      {itemType: 'issue', count: 25, allMatching: 1000},
      'All issues',
      'all 1,000 matching issues',
    ],
    [
      {itemType: 'replay', count: 2, allMatching: 2},
      'All replays',
      'all 2 matching replays',
    ],
  ] satisfies Array<[Selection, string, string]>)(
    'labels a select-all selection "%s" and names its count',
    async (selection, label, countLabel) => {
      render(
        <Fragment>
          <Publisher selection={selection} />
          <SeerSelectionToggle />
        </Fragment>
      );

      const toggle = await screen.findByRole('button', {
        name: `Include ${countLabel} in context`,
      });
      expect(toggle).toHaveTextContent(label);

      await userEvent.hover(toggle);
      expect(
        await screen.findByText(`Seer sees ${countLabel}. Click to leave them out.`)
      ).toBeInTheDocument();

      await userEvent.click(toggle);
      expect(toggle).toHaveTextContent(label);
      expect(crossOut(toggle)).toBeInTheDocument();
      expect(
        await screen.findByText(`Click to let Seer see ${countLabel}.`)
      ).toBeInTheDocument();
    }
  );

  it('crosses out the item icon when turned off, and shows it plain again when turned on', async () => {
    render(
      <Fragment>
        <Publisher selection={THREE_ISSUES} />
        <SeerSelectionToggle />
      </Fragment>
    );

    const toggle = await screen.findByRole('button', {
      name: 'Include 3 issues in context',
    });
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(shownIconPath(toggle)).toBe(iconPath(SEER_EMBED_ICONS.issue));
    expect(crossOut(toggle)).not.toBeInTheDocument();

    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    expect(shownIconPath(toggle)).toBe(iconPath(SEER_EMBED_ICONS.issue));
    expect(crossOut(toggle)).toBeInTheDocument();
    expect(toggle).toHaveTextContent('3 issues');

    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(shownIconPath(toggle)).toBe(iconPath(SEER_EMBED_ICONS.issue));
    expect(crossOut(toggle)).not.toBeInTheDocument();
  });

  it('is a single focusable toggle that the keyboard can press', async () => {
    render(
      <Fragment>
        <Publisher selection={TWO_REPLAYS} />
        <SeerSelectionToggle />
      </Fragment>
    );

    const toggle = await screen.findByRole('button', {
      name: 'Include 2 replays in context',
    });
    expect(toggle.querySelector('button')).not.toBeInTheDocument();

    await userEvent.tab();
    expect(toggle).toHaveFocus();

    await userEvent.keyboard('{Enter}');
    expect(toggle).toHaveAttribute('aria-pressed', 'false');

    await userEvent.keyboard(' ');
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
  });

  it('turns on again for the next selection', async () => {
    const {rerender} = render(
      <Fragment>
        <Publisher selection={THREE_ISSUES} />
        <SeerSelectionToggle />
      </Fragment>
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Include 3 issues in context'})
    );

    rerender(
      <Fragment>
        <Publisher selection={null} />
        <SeerSelectionToggle />
      </Fragment>
    );
    expect(screen.queryByRole('button')).not.toBeInTheDocument();

    rerender(
      <Fragment>
        <Publisher selection={ONE_ISSUE} />
        <SeerSelectionToggle />
      </Fragment>
    );
    expect(
      await screen.findByRole('button', {name: 'Include 1 issue in context'})
    ).toHaveAttribute('aria-pressed', 'true');
  });
});
