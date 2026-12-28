import {useEffect, useState} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';

import {t} from 'sentry/locale';

import {type AreaRegion, scanAnalyticsAreas} from './areaScan';
import {
  describeTrackedElement,
  scanTrackedButtons,
  type TrackedButton,
} from './buttonScan';

/**
 * Analytics XRay Mode overlays, drawn over the page. The layer takes no
 * pointer events, so the page stays usable underneath.
 *
 * - Areas: a dashed outline, labelled with its full name, around each mounted
 *   `<AnalyticsArea>`.
 * - Buttons: an outline around each button or link that sends an analytics
 *   event on click, and the event it would send on hover.
 */

// Elements mount and unmount as the user navigates; a rescan once a second
// keeps up without a mutation observer. Scroll and resize re-measure sooner.
const SCAN_INTERVAL_MS = 1000;

// Room for one line of label text above an outline.
const LABEL_HEIGHT = 18;

interface AnalyticsXRayOverlayProps {
  showAreas: boolean;
  showButtons: boolean;
}

export function AnalyticsXRayOverlay({
  showAreas,
  showButtons,
}: AnalyticsXRayOverlayProps) {
  const [areas, setAreas] = useState<AreaRegion[]>([]);
  const [buttons, setButtons] = useState<TrackedButton[]>([]);
  const [hovered, setHovered] = useState<Element | null>(null);

  useEffect(() => {
    function measure() {
      setAreas(showAreas ? scanAnalyticsAreas() : []);
      setButtons(showButtons ? scanTrackedButtons() : []);
    }
    measure();
    const intervalId = window.setInterval(measure, SCAN_INTERVAL_MS);

    let rafId: number | null = null;
    function scheduleMeasure() {
      if (rafId !== null) {
        return;
      }
      rafId = window.requestAnimationFrame(() => {
        rafId = null;
        measure();
      });
    }
    window.addEventListener('resize', scheduleMeasure);
    // Capture: most scrolling happens in nested containers, which do not
    // bubble scroll events to window.
    window.addEventListener('scroll', scheduleMeasure, true);
    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener('resize', scheduleMeasure);
      window.removeEventListener('scroll', scheduleMeasure, true);
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId);
      }
    };
  }, [showAreas, showButtons]);

  useEffect(() => {
    if (!showButtons) {
      return;
    }
    // The layer ignores the pointer, so watch the page itself.
    function handlePointerOver(event: PointerEvent) {
      const target =
        event.target instanceof Element
          ? event.target.closest('[data-analytics-click-type]')
          : null;
      setHovered(target && describeTrackedElement(target) ? target : null);
    }
    document.addEventListener('pointerover', handlePointerOver, true);
    return () => document.removeEventListener('pointerover', handlePointerOver, true);
  }, [showButtons]);

  const hoveredButton = buttons.find(button => button.element === hovered);

  return createPortal(
    <Layer data-test-id="analytics-xray-overlay">
      {areas.map((area, index) => (
        <AreaOutline
          key={`${area.name}-${index}`}
          style={{
            top: area.rect.top,
            left: area.rect.left,
            width: area.rect.width,
            height: area.rect.height,
          }}
        >
          <AreaLabel>{t('area: %s', area.name)}</AreaLabel>
        </AreaOutline>
      ))}
      {buttons.map((button, index) => (
        <ButtonOutline
          key={index}
          isDefault={button.eventKey === null && button.eventName === null}
          isHovered={button === hoveredButton}
          style={{
            top: button.rect.top,
            left: button.rect.left,
            width: button.rect.width,
            height: button.rect.height,
          }}
        />
      ))}
      {hoveredButton && (
        <ButtonLabel style={labelPosition(hoveredButton.rect)}>
          {buttonLabel(hoveredButton)}
        </ButtonLabel>
      )}
    </Layer>,
    document.body
  );
}

function buttonLabel({clickType, eventKey, eventName}: TrackedButton) {
  const key = eventKey ?? (clickType === 'button' ? 'button_click.<page path>' : null);
  if (key === null) {
    return t('on click: "%s" (Amplitude only)', eventName);
  }
  return eventName
    ? t('on click: %s "%s"', key, eventName)
    : t('on click: %s (Reload only)', key);
}

// Keep the label on screen: below the element near the top of the window, and
// right-aligned on the right half.
function labelPosition(rect: DOMRect): React.CSSProperties {
  const vertical =
    rect.top < LABEL_HEIGHT ? {top: rect.bottom} : {top: rect.top - LABEL_HEIGHT};
  const horizontal =
    rect.left > window.innerWidth / 2
      ? {right: window.innerWidth - rect.right}
      : {left: rect.left};
  return {...vertical, ...horizontal};
}

const Layer = styled('div')`
  position: fixed;
  inset: 0;
  /* Above modals, so areas inside one stay visible. The layer takes no
     pointer events, so it never blocks the modal or the command palette. */
  z-index: ${p => p.theme.zIndex.toast};
  pointer-events: none;
`;

const AreaOutline = styled('div')`
  position: fixed;
  box-sizing: border-box;
  border: 1px dashed ${p => p.theme.tokens.graphics.accent.vibrant};
`;

const AreaLabel = styled('div')`
  position: absolute;
  top: 0;
  left: 0;
  padding: 0 ${p => p.theme.space.xs};
  background: ${p => p.theme.tokens.graphics.accent.vibrant};
  color: ${p => p.theme.tokens.content.onVibrant.light};
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.xs};
  line-height: ${p => p.theme.font.lineHeight.default};
  white-space: nowrap;
  opacity: 0.85;
`;

const ButtonOutline = styled('div')<{isDefault: boolean; isHovered: boolean}>`
  position: fixed;
  box-sizing: border-box;
  /* Explicit analytics props stand out; the default \`button_click\` event,
     which every button sends, stays quiet. */
  border: ${p => (p.isHovered || !p.isDefault ? '2px solid' : '1px dotted')}
    ${p => p.theme.tokens.graphics.promotion.vibrant};
  opacity: ${p => (p.isDefault && !p.isHovered ? 0.6 : 1)};
`;

const ButtonLabel = styled('div')`
  position: fixed;
  height: ${LABEL_HEIGHT}px;
  padding: 0 ${p => p.theme.space.xs};
  background: ${p => p.theme.tokens.graphics.promotion.vibrant};
  color: ${p => p.theme.tokens.content.onVibrant.light};
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.xs};
  line-height: ${LABEL_HEIGHT}px;
  white-space: nowrap;
`;
