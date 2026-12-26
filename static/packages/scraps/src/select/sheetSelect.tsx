import type * as React from 'react';
import {useId, useLayoutEffect, useRef, useState} from 'react';
import {css, useTheme} from '@emotion/react';
import {focusWithoutScrolling, useEvent, useObjectRef} from '@react-aria/utils';
import {useOverlayTriggerState} from '@react-stately/overlays';

import {BottomSheet} from '@sentry/scraps/bottomSheet';
import {Input} from '@sentry/scraps/input';
import {Container, Stack} from '@sentry/scraps/layout';
import {PanelProvider} from '@sentry/scraps/panelProvider';
import {useTranslation} from '@sentry/scraps/translation';

import {SelectControl} from './control';
import {SelectListBox} from './listBox';
import type {SelectProps} from './props';
import {getSelectStyles, type SelectStyles} from './styles';
import type {SelectValue} from './types';
import {
  useSelectListBox,
  useSelectQuery,
  useSelectState,
  type SelectListBoxState,
  type SelectState,
} from './useSelectState';

const OPEN_KEYS = ['Enter', ' ', 'ArrowDown', 'ArrowUp'];

/** A button that opens the options in a bottom sheet with a separate search field. */
export function SheetSelect<TValue, TOption extends SelectValue<TValue>>(
  props: SelectProps<TValue, TOption>
) {
  const {disabled, openMenuOnFocus = false, size = 'md'} = props;
  const {t} = useTranslation();
  const theme = useTheme();
  const inputRef = useObjectRef(props.inputRef);
  const restoringFocus = useRef(false);
  const [focused, setFocused] = useState(false);
  const sheetId = useId();
  const {query, updateQuery} = useSelectQuery(props);
  // Same as PopoverSelect: keep the sheet controlled so re-enabling a select
  // that was disabled while open doesn't reopen it.
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  if (disabled && uncontrolledOpen) {
    setUncontrolledOpen(false);
  }
  const overlayState = useOverlayTriggerState({
    isOpen: !disabled && (props.isOpen ?? uncontrolledOpen),
    onOpenChange: open => {
      setUncontrolledOpen(open);
      if (!open) {
        updateQuery('', 'reset');
      }
      props.onOpenChange?.(open);
    },
  });
  const select = useSelectState(props, {inputRef, overlayState, query, updateQuery});
  const listBox = useSelectListBox(select, {virtualFocus: false});
  const {isOpen, multiple, selected, state} = select;

  // React Aria can skip restoration if focus moved elsewhere. Suppress opening
  // only during the restore call so a later Tab still opens the sheet.
  useEvent(inputRef, 'react-aria-focus-scope-restore', event => {
    const trigger = inputRef.current;
    if (!trigger || event.defaultPrevented) {
      return;
    }
    event.preventDefault();
    restoringFocus.current = true;
    focusWithoutScrolling(trigger);
    restoringFocus.current = false;
  });

  const selectStyles = getSelectStyles(theme, size, {
    disabled,
    focused,
    hasChips: multiple && selected.length > 0,
    hasQuery: false,
    searchable: false,
  });

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    props.onKeyDown?.(event);
    if (event.defaultPrevented || event.nativeEvent.isComposing) {
      return;
    }
    if (OPEN_KEYS.includes(event.key)) {
      event.preventDefault();
      overlayState.open();
      return;
    }
    select.handleValueKey(event);
  }

  return (
    <SelectControl
      select={select}
      selectProps={props}
      selectStyles={selectStyles}
      query=""
      onControlClick={overlayState.open}
      inputProps={{
        type: 'button',
        value: '',
        'aria-haspopup': 'dialog',
        'aria-controls': isOpen ? sheetId : undefined,
        onKeyDown,
        onFocus: event => {
          setFocused(true);
          if (restoringFocus.current) {
            return;
          }
          props.onFocus?.(event);
          if (openMenuOnFocus) {
            overlayState.open();
          }
        },
        onBlur: event => {
          setFocused(false);
          select.setFocusedChip(null);
          if (isOpen) {
            return;
          }
          state.selectionManager.setFocused(false);
          props.onBlur?.(event);
          updateQuery('', 'reset');
        },
      }}
    >
      <BottomSheet
        id={sheetId}
        isOpen={isOpen}
        onOpenChange={overlayState.setOpen}
        {...(props['aria-labelledby']
          ? {'aria-labelledby': props['aria-labelledby']}
          : {'aria-label': select.inputLabel ?? t('Select options')})}
      >
        <SheetContent
          listBox={listBox}
          select={select}
          selectProps={props}
          selectStyles={selectStyles}
        />
      </BottomSheet>
    </SelectControl>
  );
}

function SheetContent<TValue, TOption extends SelectValue<TValue>>({
  listBox,
  select,
  selectProps: props,
  selectStyles,
}: {
  listBox: SelectListBoxState;
  select: SelectState<TValue, TOption>;
  selectProps: SelectProps<TValue, TOption>;
  selectStyles: SelectStyles;
}) {
  const {t} = useTranslation();
  const contentRef = useRef<HTMLDivElement>(null);
  const [contentHeight, setContentHeight] = useState<number>();
  const {delegate, listRef, state} = select;
  const {selectionManager} = state;
  const searchLabel = t('Search options');

  // Keep the search field steady as results shrink. Include the part of the
  // list below the scroll area so new results can still expand the sheet.
  useLayoutEffect(() => {
    const content = contentRef.current;
    const list = listRef.current;
    if (props.searchable === false || state.collection.size === 0 || !content || !list) {
      return;
    }
    const fullHeight = content.offsetHeight + (list.scrollHeight - list.clientHeight);
    setContentHeight(previous => Math.max(previous ?? 0, fullHeight));
  }, [listRef, props.searchable, state.collection.size]);

  function onSearchKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    props.onKeyDown?.(event);
    if (
      event.defaultPrevented ||
      event.nativeEvent.isComposing ||
      (event.key !== 'ArrowDown' && event.key !== 'Enter')
    ) {
      return;
    }
    event.preventDefault();
    const key = selectionManager.focusedKey ?? delegate.getFirstKey();
    if (key == null) {
      return;
    }
    if (event.key === 'ArrowDown') {
      selectionManager.setFocusedKey(key);
      listRef.current?.focus();
    } else {
      select.choose(key);
    }
  }

  return (
    <PanelProvider>
      <Stack
        ref={contentRef}
        height={contentHeight === undefined ? undefined : `${contentHeight}px`}
        minHeight="0"
      >
        {props.searchable !== false && (
          <Container flexShrink={0} padding="md" paddingTop="2xs">
            <Input
              type="search"
              autoComplete="off"
              aria-label={searchLabel}
              aria-controls={select.listId}
              placeholder={searchLabel}
              value={select.query}
              onChange={event => select.changeQuery(event.currentTarget.value)}
              onKeyDown={onSearchKeyDown}
              css={css`
                font-size: 16px;
              `}
            />
          </Container>
        )}
        <SelectListBox
          select={select}
          selectProps={props}
          selectStyles={selectStyles}
          listBox={listBox}
          focusRoots={[contentRef]}
          listStyle={{minHeight: 0, overscrollBehavior: 'contain'}}
        />
      </Stack>
    </PanelProvider>
  );
}
