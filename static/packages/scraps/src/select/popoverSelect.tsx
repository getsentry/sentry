import type * as React from 'react';
import {useCallback, useEffect, useRef, useState} from 'react';
import {useTheme} from '@emotion/react';
import {useInteractOutside} from '@react-aria/interactions';
import {getItemId} from '@react-aria/listbox';
import {useSelectableCollection} from '@react-aria/selection';
import {useObjectRef} from '@react-aria/utils';

import {useOverlay} from '@sentry/scraps/useOverlay';

import {SelectControl} from './control';
import {SelectListBox} from './listBox';
import {MENU_GAP, SelectMenu} from './menu';
import type {SelectProps} from './props';
import {getSelectMenuStyle, getSelectStyles} from './styles';
import {applyStyleSlot} from './types';
import type {SelectValue} from './types';
import {useSelectListBox, useSelectQuery, useSelectState} from './useSelectState';

/** A combobox: the input keeps focus and filters, and the options open in a popover. */
export function PopoverSelect<TValue, TOption extends SelectValue<TValue>>(
  props: SelectProps<TValue, TOption>
) {
  const {
    disabled,
    maxMenuHeight = 300,
    maxMenuWidth,
    menuAlign = 'start',
    menuPortalTarget: portalTarget,
    minMenuHeight,
    openMenuOnClick = true,
    openMenuOnFocus = false,
    searchable = true,
    size = 'md',
    styles,
  } = props;
  const blurInputOnSelect = props.blurInputOnSelect ?? !props.multiple;
  const isInline = props.mode === 'inline';
  const isClosed = props.mode === 'closed';
  const menuPortalTarget = isInline ? null : portalTarget;
  const theme = useTheme();
  const inputRef = useObjectRef(props.inputRef);
  const selectRef = useRef<HTMLDivElement>(null);
  const controlRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const blurFrame = useRef<number | null>(null);
  const [focused, setFocused] = useState(false);
  const {query, updateQuery} = useSelectQuery(props);
  // Owning the open state keeps the overlay controlled whether or not the
  // caller passes isOpen, so toggling disabled doesn't switch it between modes.
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  // Close a menu that was open when the select got disabled, so enabling it
  // again doesn't reopen it.
  if (disabled && uncontrolledOpen) {
    setUncontrolledOpen(false);
  }

  const cancelSelectionBlur = useCallback(() => {
    if (blurFrame.current !== null) {
      cancelAnimationFrame(blurFrame.current);
      blurFrame.current = null;
    }
  }, []);

  useEffect(() => cancelSelectionBlur, [cancelSelectionBlur]);

  const {
    isOpen,
    isPositioned,
    state: overlayState,
    overlayRef,
    overlayProps: {ref: setOverlayElement, style: overlayStyle},
    triggerProps: {ref: setTriggerElement},
  } = useOverlay({
    isOpen: !disabled && !isClosed && (isInline || (props.isOpen ?? uncontrolledOpen)),
    onOpenChange: open => {
      setUncontrolledOpen(open);
      if (open) {
        cancelSelectionBlur();
      } else {
        updateQuery('', 'reset');
      }
      if (props.mode === undefined) {
        props.onOpenChange?.(open);
      }
    },
    position: `bottom-${menuAlign}`,
    offset: MENU_GAP,
    strategy: menuPortalTarget ? 'fixed' : 'absolute',
    type: 'listbox',
    isKeyboardDismissDisabled: true,
    isDismissable: false,
  });
  const setControlElement = useCallback(
    (element: HTMLDivElement | null) => {
      controlRef.current = element;
      setTriggerElement(element);
    },
    [setTriggerElement]
  );
  useInteractOutside({
    ref: selectRef,
    isDisabled: !isOpen,
    onInteractOutside: event => {
      if (event.target instanceof Node && !overlayRef.current?.contains(event.target)) {
        overlayState.close();
      }
    },
  });

  const menuStyle = applyStyleSlot(
    styles,
    'menu',
    {
      ...getSelectMenuStyle(theme),
      ...(isInline && {position: 'initial'}),
      maxWidth:
        maxMenuWidth === 'trigger' ? (overlayStyle?.minWidth ?? '100%') : maxMenuWidth,
    },
    {}
  );
  const select = useSelectState(props, {
    inputRef,
    overlayState,
    query,
    updateQuery,
    lockMenuWidth: menuStyle.width === 'max-content',
    afterChoose: fromKeyboard => {
      if (!blurInputOnSelect) {
        return;
      }
      const input = inputRef.current;
      if (fromKeyboard) {
        input?.blur();
        return;
      }
      // React Aria keeps focus on the input until the pointer press finishes.
      blurFrame.current = requestAnimationFrame(() => {
        blurFrame.current = null;
        input?.blur();
      });
    },
  });
  const {choose, delegate, multiple, selected, selectedOptionKey, state, virtual} =
    select;
  const {selectionManager} = state;
  const focusedKey = selectionManager.focusedKey;

  const {collectionProps} = useSelectableCollection({
    selectionManager,
    keyboardDelegate: delegate,
    ref: inputRef,
    shouldFocusWrap: true,
    shouldUseVirtualFocus: true,
    disallowTypeAhead: true,
    disallowSelectAll: true,
    disallowEmptySelection: true,
    isVirtualized: select.virtualized,
  });
  const listBox = useSelectListBox(select, {
    virtualFocus: true,
    isMenuPositioned: menuStyle.position === 'initial' || isPositioned,
  });

  const selectStyles = getSelectStyles(theme, size, {
    disabled,
    focused,
    hasChips: multiple && selected.length > 0,
    hasQuery: query !== '',
    searchable,
  });

  function handleMenuKey(event: React.KeyboardEvent<HTMLInputElement>): boolean {
    const isSpaceAction = event.key === ' ' && (!searchable || !query);
    if (isSpaceAction && !isOpen) {
      event.preventDefault();
      overlayState.open();
      return true;
    }
    if (isOpen && (event.key === 'Enter' || isSpaceAction)) {
      event.preventDefault();
      const key = focusedKey ?? delegate.getFirstKey();
      if (key != null) {
        choose(key, {fromKeyboard: true});
      }
      return true;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!isOpen || focusedKey == null) {
        const edgeKey =
          event.key === 'ArrowDown' ? delegate.getFirstKey() : delegate.getLastKey();
        selectionManager.setFocusedKey(isOpen ? edgeKey : (selectedOptionKey ?? edgeKey));
        overlayState.open();
      } else {
        collectionProps.onKeyDown?.(event);
      }
      return true;
    }
    if (
      isOpen &&
      focusedKey != null &&
      ['PageUp', 'PageDown', 'Home', 'End'].includes(event.key)
    ) {
      collectionProps.onKeyDown?.(event);
      return true;
    }
    return false;
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    props.onKeyDown?.(event);
    if (event.defaultPrevented || event.nativeEvent.isComposing) {
      return;
    }
    if (!handleMenuKey(event) && !query) {
      select.handleValueKey(event);
    }
  }

  function closeOnEscape(event: React.KeyboardEvent<HTMLDivElement>) {
    if (
      !isOpen ||
      event.defaultPrevented ||
      event.nativeEvent.isComposing ||
      event.key !== 'Escape'
    ) {
      return;
    }

    const input = inputRef.current;
    const fromMenu =
      event.target instanceof Node && overlayRef.current?.contains(event.target);
    if (event.target !== input && !fromMenu) {
      return;
    }

    event.preventDefault();
    event.stopPropagation();
    if (fromMenu) {
      input?.focus();
    }
    overlayState.close();
  }

  return (
    <SelectControl
      select={select}
      selectProps={props}
      selectStyles={selectStyles}
      containerRef={selectRef}
      controlRef={setControlElement}
      onContainerKeyDown={closeOnEscape}
      query={query}
      onControlClick={event => {
        if (
          openMenuOnClick &&
          (!isOpen || event.target !== inputRef.current || !searchable)
        ) {
          overlayState.toggle();
        }
      }}
      inputProps={{
        type: 'text',
        role: 'combobox',
        value: query,
        readOnly: !searchable,
        'aria-autocomplete': searchable ? 'list' : 'none',
        'aria-controls': isOpen ? select.listId : undefined,
        'aria-activedescendant':
          isOpen &&
          focusedKey != null &&
          virtual.rows.some(row => row.node.key === focusedKey)
            ? getItemId(state, focusedKey)
            : undefined,
        onChange: event => select.changeQuery(event.currentTarget.value),
        onKeyDown,
        onPointerDown: cancelSelectionBlur,
        onFocus: event => {
          cancelSelectionBlur();
          setFocused(true);
          selectionManager.setFocused(true);
          props.onFocus?.(event);
          if (openMenuOnFocus) {
            overlayState.open();
          }
        },
        onBlur: event => {
          setFocused(false);
          selectionManager.setFocused(false);
          select.setFocusedChip(null);
          if (overlayRef.current?.contains(event.relatedTarget)) {
            return;
          }
          props.onBlur?.(event);
          if (isOpen) {
            overlayState.close();
          } else {
            updateQuery('', 'reset');
          }
        },
      }}
    >
      {isOpen && (
        <SelectMenu
          controlRef={controlRef}
          isInsideModal={props.isInsideModal}
          menuPortalTarget={menuPortalTarget}
          menuRef={menuRef}
          menuStyle={menuStyle}
          onBlurOutside={event => {
            props.onBlur?.(event);
            overlayState.close();
          }}
          overlayStyle={overlayStyle}
          setOverlayElement={setOverlayElement}
          styles={styles}
          virtual={virtual}
          virtualized={select.virtualized}
          widestKey={select.widestKey}
        >
          <SelectListBox
            select={select}
            selectProps={props}
            selectStyles={selectStyles}
            listBox={listBox}
            focusRoots={[controlRef, menuRef]}
            listStyle={{maxHeight: maxMenuHeight, minHeight: minMenuHeight ?? 0}}
          />
        </SelectMenu>
      )}
    </SelectControl>
  );
}
