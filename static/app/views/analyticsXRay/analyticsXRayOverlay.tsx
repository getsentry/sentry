import {useEffect, useState} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';

import {t} from 'sentry/locale';
import {
  type CapturedAnalyticsEvent,
  getKnownAnalyticsEvents,
  useCapturedAnalyticsEvents,
} from 'sentry/utils/analytics/analyticsXRay';

import {type AreaRegion, scanAnalyticsAreas} from './areaScan';
import {scanTrackedButtons, type TrackedButton} from './buttonScan';
import {scanInteractiveElements, type ScanResult} from './handlerScan';

/**
 * Analytics XRay Mode overlays, drawn over the page. The layer takes no
 * pointer events, so the page stays usable underneath.
 *
 * - Areas (the main mode): a dashed outline around each mounted
 *   `<AnalyticsArea>`; a badge on every interactive element whose handlers can
 *   emit a known analytics event, with the event keys on hover; and a short
 *   flash on the element that emitted an event when it is clicked. Every
 *   emitted event is also printed to the console with its params.
 * - Buttons: an outline around each scraps button or link that sends an
 *   analytics event on click, and the event it would send on hover.
 */

// The scan reads fibers and handler source for every interactive element, a
// few ms per run. Once a second keeps up with UI changes without a mutation
// observer; positions are re-measured more often on scroll and resize.
const SCAN_INTERVAL_MS = 1000;
const FLASH_DURATION_MS = 3000;

// Navigation items emit on every click and would badge the whole sidebar.
const NAVIGATION_PREFIX = 'navigation.';

interface Marker {
  el: Element;
  keys: string[];
  rect: DOMRect;
}

function visibleRect(el: Element): DOMRect | null {
  const rect = el.getBoundingClientRect();
  if (rect.width === 0 && rect.height === 0) {
    return null;
  }
  if (rect.bottom < 0 || rect.top > window.innerHeight) {
    return null;
  }
  return rect;
}

function measure(results: ScanResult[]): Marker[] {
  const markers: Marker[] = [];
  for (const {el, keys} of results) {
    const shown = keys.filter(key => !key.startsWith(NAVIGATION_PREFIX));
    const rect = shown.length ? visibleRect(el) : null;
    if (rect) {
      markers.push({el, keys: shown, rect});
    }
  }
  return markers;
}

/**
 * One click often emits several events (a generic button click plus the
 * feature's own event). They share one outline so the labels don't stack.
 */
function groupFlashes(events: CapturedAnalyticsEvent[]) {
  const byElement = new Map<Element, string[]>();
  for (const event of events) {
    const el =
      event.target?.closest('button, a, [role="button"], [role="menuitem"]') ??
      event.target;
    if (!el || !event.eventKey) {
      continue;
    }
    byElement.set(el, [...(byElement.get(el) ?? []), event.eventKey]);
  }
  return Array.from(byElement, ([el, keys]) => ({el, keys}));
}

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
  const events = useCapturedAnalyticsEvents();
  const [scan, setScan] = useState<ScanResult[]>([]);
  const [markers, setMarkers] = useState<Marker[]>([]);
  const [areas, setAreas] = useState<AreaRegion[]>([]);
  const [buttons, setButtons] = useState<TrackedButton[]>([]);
  const [hovered, setHovered] = useState<Element | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    function runScan() {
      setScan(
        showAreas
          ? scanInteractiveElements(new Set(getKnownAnalyticsEvents().keys()))
          : []
      );
      setNow(Date.now());
    }
    runScan();
    const intervalId = window.setInterval(runScan, SCAN_INTERVAL_MS);
    return () => window.clearInterval(intervalId);
  }, [showAreas]);

  useEffect(() => {
    // A new scan arrives every SCAN_INTERVAL_MS, which re-runs this effect, so
    // areas and buttons are re-measured on the same beat.
    function measureAll() {
      setMarkers(showAreas ? measure(scan) : []);
      setAreas(showAreas ? scanAnalyticsAreas() : []);
      setButtons(showButtons ? scanTrackedButtons() : []);
    }
    measureAll();

    let rafId: number | null = null;
    function scheduleMeasure() {
      if (rafId !== null) {
        return;
      }
      rafId = window.requestAnimationFrame(() => {
        rafId = null;
        measureAll();
      });
    }
    window.addEventListener('resize', scheduleMeasure);
    // Capture: most scrolling happens in nested containers, which do not
    // bubble scroll events to window.
    window.addEventListener('scroll', scheduleMeasure, true);
    return () => {
      window.removeEventListener('resize', scheduleMeasure);
      window.removeEventListener('scroll', scheduleMeasure, true);
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId);
      }
    };
  }, [scan, showAreas, showButtons]);

  useEffect(() => {
    // The layer ignores the pointer, so hover is read from the page itself.
    function onPointerOver(event: PointerEvent) {
      const target = event.target instanceof Element ? event.target : null;
      setHovered(target);
    }
    document.addEventListener('pointerover', onPointerOver, true);
    return () => document.removeEventListener('pointerover', onPointerOver, true);
  }, []);

  const trackedTarget = hovered?.closest('[data-analytics-click-type]');
  const hoveredButton = trackedTarget
    ? buttons.find(button => button.element === trackedTarget)
    : undefined;

  const knownEvents = getKnownAnalyticsEvents();
  // Markers are in document order, so the last one that contains the pointer
  // is the innermost: a nested control wins over the control that wraps it.
  const hoveredMarker = hovered
    ? markers.findLast(marker => marker.el.contains(hovered))
    : undefined;
  const flashes = groupFlashes(
    events.filter(
      event => event.target?.isConnected && now - event.time < FLASH_DURATION_MS
    )
  );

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
      {markers.map((marker, index) => (
        <Badge
          key={index}
          style={{top: marker.rect.top - 4, left: marker.rect.right - 4}}
        />
      ))}
      {hoveredMarker && (
        <Outline
          kind="badge"
          style={{
            top: hoveredMarker.rect.top,
            left: hoveredMarker.rect.left,
            width: hoveredMarker.rect.width,
            height: hoveredMarker.rect.height,
          }}
        >
          <Label
            kind="badge"
            flip={hoveredMarker.rect.top < 24}
            alignEnd={hoveredMarker.rect.left > window.innerWidth / 2}
          >
            {hoveredMarker.keys.length > 1 ? t('may emit one of: ') : t('on click: ')}
            {hoveredMarker.keys
              .map(key => {
                const name = knownEvents.get(key);
                return name ? `${key} ("${name}")` : key;
              })
              .join(' | ')}
          </Label>
        </Outline>
      )}
      {flashes.map(({el, keys}) => {
        const rect = el.getBoundingClientRect();
        return (
          <Outline
            key={keys.join()}
            kind="fired"
            style={{
              top: rect.top,
              left: rect.left,
              width: rect.width,
              height: rect.height,
            }}
          >
            <Label
              kind="fired"
              flip={rect.top < 24}
              alignEnd={rect.left > window.innerWidth / 2}
            >
              {t('fired: %s', keys.join(' + '))}
            </Label>
          </Outline>
        );
      })}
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

type MarkerKind = 'badge' | 'fired';

const MARKER_COLOR = {badge: 'promotion', fired: 'success'} as const;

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
  /* Above modals, so areas and controls inside one stay visible. The layer
     takes no pointer events, so it never blocks the modal or the command
     palette. */
  z-index: ${p => p.theme.zIndex.toast};
  pointer-events: none;
`;

const Badge = styled('div')`
  position: fixed;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: ${p => p.theme.tokens.graphics[MARKER_COLOR.badge].vibrant};
`;

const Outline = styled('div')<{kind: MarkerKind}>`
  position: fixed;
  box-sizing: border-box;
  border: 2px solid ${p => p.theme.tokens.graphics[MARKER_COLOR[p.kind]].vibrant};
`;

const Label = styled('div')<{alignEnd: boolean; flip: boolean; kind: MarkerKind}>`
  position: absolute;
  /* Keep labels for elements near the right edge inside the viewport. */
  ${p => (p.alignEnd ? 'right: -2px;' : 'left: -2px;')}
  ${p => (p.flip ? 'top: 100%;' : 'bottom: 100%;')}
  padding: 0 ${p => p.theme.space.xs};
  background: ${p => p.theme.tokens.graphics[MARKER_COLOR[p.kind]].vibrant};
  color: ${p => p.theme.tokens.content.onVibrant.light};
  font-family: ${p => p.theme.font.family.mono};
  font-size: ${p => p.theme.font.size.xs};
  line-height: ${p => p.theme.font.lineHeight.default};
  white-space: nowrap;
`;

// Areas are large and nest, so a dashed, muted outline keeps the element
// badges readable on top of them.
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
