import type * as React from 'react';
import {useState} from 'react';
import {createPortal} from 'react-dom';
import {type CSSObject, useTheme} from '@emotion/react';
import type {Key} from '@react-types/shared';

import {Container} from '@sentry/scraps/layout';
import {PanelProvider} from '@sentry/scraps/panelProvider';
import {TooltipContext} from '@sentry/scraps/tooltip';
import {
  useVirtualMenuWidth,
  type VirtualCollection,
} from '@sentry/scraps/useVirtualCollection';

import {applyStyleSlot} from './types';
import type {StylesConfig} from './types';

export const MENU_GAP = 8;

/** The positioned popover around the option list. */
export function SelectMenu({
  children,
  controlRef,
  isInsideModal,
  menuPortalTarget,
  menuRef,
  menuStyle,
  onBlurOutside,
  overlayStyle,
  setOverlayElement,
  styles,
  virtual,
  virtualized,
  widestKey,
}: {
  children: React.ReactNode;
  controlRef: React.RefObject<HTMLDivElement | null>;
  menuRef: React.RefObject<HTMLDivElement | null>;
  menuStyle: CSSObject;
  onBlurOutside: React.FocusEventHandler<HTMLDivElement>;
  setOverlayElement: React.Ref<HTMLDivElement>;
  virtual: VirtualCollection<unknown>;
  virtualized: boolean;
  isInsideModal?: boolean;
  menuPortalTarget?: HTMLElement | null;
  overlayStyle?: React.CSSProperties;
  styles?: Pick<StylesConfig, 'menuPortal'>;
  widestKey?: Key;
}) {
  const theme = useTheme();
  const [lockedMenuWidth, setLockedMenuWidth] = useState<number>();
  const [tooltipContainer, setTooltipContainer] = useState<HTMLDivElement | null>(null);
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
          onBlurOutside(event);
        }
      }}
    >
      <TooltipContext value={{container: tooltipContainer, focusable: true}}>
        <PanelProvider>
          <div ref={menuRef} css={[menuStyle, lockedMenuStyle]}>
            {children}
          </div>
        </PanelProvider>
      </TooltipContext>
      <Container display="contents" ref={setTooltipContainer} />
    </div>
  );

  return menuPortalTarget ? createPortal(menu, menuPortalTarget) : menu;
}
