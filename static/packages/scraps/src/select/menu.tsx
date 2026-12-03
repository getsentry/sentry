import type * as React from 'react';
import {useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {type CSSObject, useTheme} from '@emotion/react';
import type {useListBox} from '@react-aria/listbox';
import type {ListState} from '@react-stately/list';
import type {Key} from '@react-types/shared';

import {PanelProvider} from '@sentry/scraps/panelProvider';
import type {FormSize} from '@sentry/scraps/theme';
import {useTranslation} from '@sentry/scraps/translation';
import {
  useVirtualMenuWidth,
  type VirtualCollection,
  VirtualRows,
} from '@sentry/scraps/useVirtualCollection';

import {SelectOption, SelectSection} from './option';
import {CREATE_KEY} from './options';
import type {getSelectStyles} from './styles';
import {applyStyleSlot} from './types';
import type {SelectComponents, SelectValue, StylesConfig} from './types';
import {isRenderable} from './utils';

export const MENU_GAP = 8;

export function SelectMenu<TValue, TOption extends SelectValue<TValue>>({
  controlRef,
  footerRef,
  isInsideModal,
  isLoading,
  listBoxProps,
  listRef,
  loadingMessage,
  maxMenuHeight,
  menuFooter,
  menuPortalTarget,
  menuStyle,
  minMenuHeight,
  multiple,
  noOptionsMessage,
  onClose,
  OptionLabel,
  overlayStyle,
  query,
  rowsByKey,
  selectStyles,
  setOverlayElement,
  showCreateOptionIcon,
  showDividers,
  size,
  state,
  styles,
  virtual,
  virtualized,
  widestKey,
}: {
  controlRef: React.RefObject<HTMLDivElement | null>;
  footerRef: React.Ref<HTMLDivElement>;
  listBoxProps: ReturnType<typeof useListBox>['listBoxProps'];
  listRef: React.Ref<HTMLUListElement>;
  maxMenuHeight: number;
  menuStyle: CSSObject;
  multiple: boolean;
  onClose: () => void;
  query: string;
  rowsByKey: ReadonlyMap<Key, TOption>;
  selectStyles: Pick<
    ReturnType<typeof getSelectStyles>,
    'heading' | 'menuList' | 'message'
  >;
  setOverlayElement: React.Ref<HTMLDivElement>;
  size: FormSize;
  state: ListState<unknown>;
  virtual: VirtualCollection<unknown>;
  virtualized: boolean;
  OptionLabel?: SelectComponents<TOption>['OptionLabel'];
  isInsideModal?: boolean;
  isLoading?: boolean;
  loadingMessage?: () => React.ReactNode;
  menuFooter?: React.ReactNode;
  menuPortalTarget?: HTMLElement | null;
  minMenuHeight?: number;
  noOptionsMessage?: (state: {inputValue: string}) => React.ReactNode;
  overlayStyle?: React.CSSProperties;
  showCreateOptionIcon?: boolean;
  showDividers?: boolean;
  styles?: StylesConfig<TValue, TOption>;
  widestKey?: Key;
}) {
  const theme = useTheme();
  const menuRef = useRef<HTMLDivElement>(null);
  const [lockedMenuWidth, setLockedMenuWidth] = useState<number>();
  const shouldLockMenuWidth = virtualized && menuStyle.width === 'max-content';
  useVirtualMenuWidth({
    enabled: shouldLockMenuWidth,
    isWidthCandidateMounted: virtual.rows.some(row => row.node.key === widestKey),
    isWidthLocked: lockedMenuWidth !== undefined,
    menuRef,
    onLockWidth: setLockedMenuWidth,
  });

  const lockedMenuStyle =
    !shouldLockMenuWidth || lockedMenuWidth === undefined
      ? undefined
      : {width: lockedMenuWidth, maxWidth: menuStyle.maxWidth ?? '100%'};
  const positionStyle: CSSObject = {
    ...(menuStyle.position === 'initial' ? {marginBlockStart: MENU_GAP} : overlayStyle),
    display: 'flex',
    flexDirection: 'column',
    zIndex: isInsideModal ? theme.zIndex.modal + 1 : theme.zIndex.dropdown,
  };
  const isEmpty = state.collection.size === 0;
  const menuListStyle = {
    ...selectStyles.menuList,
    padding: isEmpty ? 0 : selectStyles.menuList.padding,
    maxHeight: maxMenuHeight,
    minHeight: minMenuHeight ?? 0,
  };
  const menu = (
    <div
      ref={setOverlayElement}
      data-overlay-root=""
      css={
        menuPortalTarget
          ? applyStyleSlot(styles, 'menuPortal', positionStyle, {})
          : positionStyle
      }
      onBlur={event => {
        if (
          !event.currentTarget.contains(event.relatedTarget) &&
          !controlRef.current?.contains(event.relatedTarget)
        ) {
          onClose();
        }
      }}
    >
      <PanelProvider>
        <div ref={menuRef} css={[menuStyle, lockedMenuStyle]}>
          <ul {...listBoxProps} ref={listRef} css={menuListStyle}>
            <VirtualRows
              virtual={virtual}
              renderRow={row => (
                <SelectOption
                  row={row}
                  state={state}
                  option={rowsByKey.get(row.node.key)}
                  size={size}
                  multiple={multiple}
                  virtualized={virtualized}
                  showDividers={showDividers}
                  showCreateOptionIcon={showCreateOptionIcon}
                  OptionLabel={OptionLabel}
                  styleOption={styles?.option}
                  create={row.node.key === CREATE_KEY}
                />
              )}
              renderSection={(section, children) => (
                <SelectSection row={section} headingStyle={selectStyles.heading}>
                  {children}
                </SelectSection>
              )}
            />
          </ul>
          {isEmpty && (
            <EmptyMessage
              isLoading={isLoading}
              loadingMessage={loadingMessage}
              noOptionsMessage={noOptionsMessage}
              query={query}
              style={selectStyles.message}
            />
          )}
          {menuFooter && <div ref={footerRef}>{menuFooter}</div>}
        </div>
      </PanelProvider>
    </div>
  );

  return menuPortalTarget ? createPortal(menu, menuPortalTarget) : menu;
}

function EmptyMessage({
  isLoading,
  loadingMessage,
  noOptionsMessage,
  query,
  style,
}: {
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
    <div role="status" css={style}>
      {message}
    </div>
  );
}
