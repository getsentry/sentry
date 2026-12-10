import type * as React from 'react';
import {Fragment} from 'react';
import type {CSSObject} from '@emotion/react';
import {isFocusable} from '@react-aria/utils';

import {Container} from '@sentry/scraps/layout';
import {useTranslation} from '@sentry/scraps/translation';
import {VirtualRows} from '@sentry/scraps/useVirtualCollection';

import {SelectOption, SelectSection} from './option';
import {CREATE_KEY} from './options';
import type {SelectProps} from './props';
import type {SelectStyles} from './styles';
import type {SelectValue} from './types';
import type {SelectListBoxState, SelectState} from './useSelectState';
import {isRenderable} from './utils';

/** The options, the empty message, and the footer. The popover and the sheet wrap it. */
export function SelectListBox<TValue, TOption extends SelectValue<TValue>>({
  focusRoots,
  listBox,
  listStyle,
  select,
  selectProps: props,
  selectStyles,
}: {
  /** Clicks on static content keep focus while it is inside one of these elements. */
  focusRoots: ReadonlyArray<React.RefObject<HTMLElement | null>>;
  listBox: SelectListBoxState;
  listStyle: CSSObject;
  select: SelectState<TValue, TOption>;
  selectProps: SelectProps<TValue, TOption>;
  selectStyles: Pick<SelectStyles, 'heading' | 'menuList' | 'message'>;
}) {
  const {state, virtual} = select;
  const isEmpty = state.collection.size === 0;
  const menuListStyle = {
    ...selectStyles.menuList,
    padding: isEmpty ? 0 : selectStyles.menuList.padding,
    ...listStyle,
  };

  function keepFocusOnMouseDown(event: React.MouseEvent<HTMLDivElement>): void {
    const {currentTarget, target} = event;
    if (
      event.defaultPrevented ||
      !(target instanceof Element) ||
      !currentTarget.contains(target)
    ) {
      return;
    }

    const focused = currentTarget.ownerDocument.activeElement;
    if (!focusRoots.some(root => root.current?.contains(focused))) {
      return;
    }

    for (let element: Element | null = target; element; element = element.parentElement) {
      if (isFocusable(element)) {
        return;
      }

      if (element === currentTarget) {
        event.preventDefault();
        return;
      }
    }
  }

  return (
    <Fragment>
      <ul {...listBox.listBoxProps} ref={listBox.attachList} css={menuListStyle}>
        <VirtualRows
          virtual={virtual}
          renderRow={row => (
            <SelectOption
              row={row}
              state={state}
              option={select.rowsByKey.get(row.node.key)}
              size={select.size}
              multiple={select.multiple}
              showDividers={props.showDividers}
              showCreateOptionIcon={props.showCreateOptionIcon}
              OptionLabel={props.components?.OptionLabel}
              styleOption={props.styles?.option}
              create={row.node.key === CREATE_KEY}
            />
          )}
          renderSection={(section, children) => (
            <SelectSection
              row={section}
              headingStyle={selectStyles.heading}
              onHeadingMouseDown={keepFocusOnMouseDown}
            >
              {children}
            </SelectSection>
          )}
        />
      </ul>
      {isEmpty && (
        <EmptyMessage
          isLoading={props.isLoading}
          loadingMessage={props.loadingMessage}
          noOptionsMessage={props.noOptionsMessage}
          onMouseDown={keepFocusOnMouseDown}
          query={select.query}
          style={selectStyles.message}
        />
      )}
      {props.menuFooter && (
        <Container flexShrink={0} onMouseDown={keepFocusOnMouseDown}>
          {props.menuFooter}
        </Container>
      )}
    </Fragment>
  );
}

function EmptyMessage({
  isLoading,
  loadingMessage,
  noOptionsMessage,
  onMouseDown,
  query,
  style,
}: {
  onMouseDown: React.MouseEventHandler<HTMLDivElement>;
  query: string;
  style: CSSObject;
  isLoading?: boolean;
  loadingMessage?: () => React.ReactNode;
  noOptionsMessage?: (state: {inputValue: string}) => React.ReactNode;
}) {
  const {t} = useTranslation();
  const message = isLoading
    ? loadingMessage
      ? loadingMessage()
      : t('Loading...')
    : noOptionsMessage
      ? noOptionsMessage({inputValue: query})
      : t('No options');

  if (!isRenderable(message)) {
    return null;
  }

  return (
    <div role="status" css={style} onMouseDown={onMouseDown}>
      {message}
    </div>
  );
}
