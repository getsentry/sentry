import type {ReactNode} from 'react';
import {useCallback, useLayoutEffect, useRef, useState} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';

import {DEFAULT_FILTER_KEY_MENU_WIDTH} from 'sentry/components/searchQueryBuilder/context';
import {tn} from 'sentry/locale';

const PAGE_EDGE_PADDING_PX = 16;
const MENU_WIDTH_VAR = '--series-filter-menu-width';

const TRAILING_INPUT_SELECTOR =
  '[data-test-id="query-builder-input"], [data-test-id="arithmetic-builder-input"]';
const FIELD_SELECTOR =
  '[data-test-id="search-query-builder"], [data-test-id="arithmetic-builder"]';
const MENU_OPEN = ':has(> [data-query-builder-menu] [data-overlay])';
const PANEL_CHROME_SELECTOR = `[data-test-id="search-query-builder-panel"]${MENU_OPEN}::before, [data-test-id="arithmetic-builder-panel"]${MENU_OPEN}::before`;

const EDITING_VALUE_SELECTOR = '[data-test-id="filter-value-editing"]';
const CLIPPED_VALUE_SELECTOR = '[data-overflowing]';
const VALUE_CHIP_LABEL_SELECTOR = '[data-value-chip-label]';
const EXPANDED_VALUE_ATTRIBUTE = 'data-expanded-value';

/**
 * Marks a filter whose value is cut off at the column edge when that value is
 * clicked, so it opens below its key in full while it is edited. A value that fits
 * keeps editing in place, so nothing moves under the pointer.
 */
function markClippedValue(event: React.MouseEvent) {
  if (!(event.target instanceof Element)) {
    return;
  }
  const row = event.target.closest<HTMLElement>('[role="row"]');
  if (!row || row.querySelector(EDITING_VALUE_SELECTOR)) {
    return;
  }
  row.toggleAttribute(
    EXPANDED_VALUE_ATTRIBUTE,
    Boolean(event.target.closest('button')?.querySelector(CLIPPED_VALUE_SELECTOR))
  );
}

/**
 * Counts the tokens that sit below the first line of the field. Empty rows are the
 * free text inputs between tokens and are not something the user added.
 */
function countHiddenTokens(field: HTMLElement, collapsedHeight: number) {
  const visibleBottom = field.getBoundingClientRect().top + collapsedHeight;
  // Function tokens nest a grid of argument rows; count only the top-level tokens.
  const tokenGrid = field.querySelector('[role="grid"]');
  return Array.from(field.querySelectorAll<HTMLElement>('[role="row"]')).filter(
    row =>
      row.closest('[role="grid"]') === tokenGrid &&
      row.textContent?.trim() &&
      row.getBoundingClientRect().bottom > visibleBottom
  ).length;
}

/**
 * Keeps a series filter bar or equation builder to one line in the toolbar column,
 * with a count of the tokens that wrap below it. While focused it shows every line at
 * the same width, so nothing above the pointer moves, and its suggestions open as an
 * overlay at the filter key menu width.
 */
export function ExpandableFilterSearchBar({children}: {children: ReactNode}) {
  const theme = useTheme();
  const ref = useRef<HTMLDivElement>(null);
  const [isOpen, setIsOpen] = useState(false);
  const [hiddenCount, setHiddenCount] = useState(0);

  const collapsedHeight = parseFloat(theme.form.md.minHeight);

  useLayoutEffect(() => {
    const field = ref.current?.querySelector<HTMLElement>(FIELD_SELECTOR);
    if (!field) {
      return;
    }

    const update = () => setHiddenCount(countHiddenTokens(field, collapsedHeight));
    update();
    // Wrapping changes when the column resizes and when tokens are added or removed,
    // including when the URL changes the query without focusing the field.
    const resizeObserver = new ResizeObserver(update);
    resizeObserver.observe(field);
    const mutationObserver = new MutationObserver(update);
    mutationObserver.observe(field, {childList: true, subtree: true});
    return () => {
      resizeObserver.disconnect();
      mutationObserver.disconnect();
    };
  }, [collapsedHeight]);

  const open = useCallback(() => {
    const el = ref.current;
    if (!el) {
      return;
    }
    const {left} = el.getBoundingClientRect();
    const available = document.documentElement.clientWidth - left - PAGE_EDGE_PADDING_PX;
    el.style.setProperty(
      MENU_WIDTH_VAR,
      `${Math.max(el.offsetWidth, Math.min(DEFAULT_FILTER_KEY_MENU_WIDTH, available))}px`
    );
    setIsOpen(true);
  }, []);

  const closeAfterBlur = useCallback(() => {
    // Focus can pass through the body while it moves between a token and its menu.
    requestAnimationFrame(() => {
      if (!ref.current?.contains(document.activeElement)) {
        setIsOpen(false);
      }
    });
  }, []);

  const focusTrailingInput = () => {
    const input = ref.current?.querySelector<HTMLInputElement>(TRAILING_INPUT_SELECTOR);
    if (!input) {
      return;
    }
    // Focus the grid row first so React Aria moves its focused key to the input.
    // Otherwise it keeps the key on a filter token, which takes focus straight back.
    input.closest<HTMLElement>('[role="row"]')?.focus();
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  };

  return (
    <Wrapper
      ref={ref}
      data-open={isOpen ? '' : undefined}
      data-hidden-tokens={hiddenCount > 0 ? '' : undefined}
      onFocusCapture={open}
      onBlurCapture={closeAfterBlur}
      onClickCapture={markClippedValue}
    >
      {children}
      {!isOpen && hiddenCount > 0 ? (
        <Flex
          position="absolute"
          top="0"
          right={theme.space.sm}
          height={theme.form.md.minHeight}
          align="center"
        >
          <Button
            size="zero"
            variant="transparent"
            aria-label={tn('Show %s more filter', 'Show %s more filters', hiddenCount)}
            data-test-id="hidden-token-count"
            // Keep focus off the button so it moves straight into the field.
            onPointerDown={event => event.preventDefault()}
            onClick={focusTrailingInput}
          >
            <Tag variant="muted">+{hiddenCount}</Tag>
          </Button>
        </Flex>
      ) : null}
    </Wrapper>
  );
}

const Wrapper = styled('div')`
  width: 100%;
  min-width: 0;
  position: relative;
  /* Keep inactive rows below the active filter's suggestions. */
  z-index: ${p => p.theme.zIndex.header - 1};

  ${FIELD_SELECTOR} {
    max-width: 100%;
    resize: none;
  }

  /* The measuring overlay sits above the input and swallows caret placement clicks. */
  [data-hidden-text] {
    pointer-events: none;
  }

  &:not([data-open]) {
    ${FIELD_SELECTOR} {
      max-height: ${p => p.theme.form.md.minHeight};
      /* Clip rather than hide, so the field is not a scroll container. Focusing a
       * filter on a lower line (as the +N count does) would otherwise scroll the
       * field, and the browser restores that offset each time it closes, leaving a
       * later line in view and the filters above it out of the count. */
      overflow: hidden;
      overflow: clip;
    }

    /* Rows stay the same width either way, so only the gap between lines changes. A
     * wider gap keeps the top of the second line out of the clipped first line. */
    [role='grid'] {
      row-gap: ${p => p.theme.space.lg};
    }
  }

  &[data-open] {
    z-index: ${p => p.theme.zIndex.header};
  }

  /* Leaves the count its own room at the end of the first line, open or closed, so
   * opening the field does not reflow it. */
  &[data-hidden-tokens] ${FIELD_SELECTOR} {
    padding-right: ${p => p.theme.space.lg};
  }

  /* A long key shares the room with its value, so in a narrow column both are cut
   * to an ellipsis rather than the value disappearing. */
  [role='gridcell']:has(> [data-filter-key]) {
    min-width: 0;
  }

  [data-filter-key] {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* A clipped value being edited takes its own line under the key and operator, and
   * wraps there at the column width instead of shrinking beside the key. */
  [role='row'][${EXPANDED_VALUE_ATTRIBUTE}]:has(${EDITING_VALUE_SELECTOR}) {
    --search-token-height: auto;
    --search-token-columns: auto auto minmax(0, 1fr) auto;
    width: 100%;
    height: auto;

    [role='gridcell']:has(${EDITING_VALUE_SELECTOR}) {
      grid-row: 2;
      grid-column: 1 / -1;
    }

    [role='gridcell']:last-child {
      grid-column: -2;
    }

    ${EDITING_VALUE_SELECTOR} {
      flex-wrap: wrap;
      height: auto;
      overflow: visible;
    }

    ${VALUE_CHIP_LABEL_SELECTOR} {
      max-width: none;
      white-space: normal;
      overflow-wrap: anywhere;
      text-align: start;
    }
  }

  /* Suggestions float under the field at the filter key menu width, rather than
   * joining the field in one panel the width of the toolbar column. */
  ${PANEL_CHROME_SELECTOR} {
    display: none;
  }

  [data-query-builder-menu]:has([data-overlay]) {
    top: calc(100% + ${p => p.theme.space.xs});
    left: 0;
    right: auto;
    width: var(${MENU_WIDTH_VAR}, 100%);
    border-top: 1px solid ${p => p.theme.tokens.border.primary};
    border-radius: ${p => p.theme.radius.md};
    box-shadow: ${p => p.theme.shadow.medium};
  }
`;
