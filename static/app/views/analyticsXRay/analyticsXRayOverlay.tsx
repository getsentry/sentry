import {Fragment, useEffect, useState} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';

import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import {
  type CapturedAnalyticsEvent,
  clearCapturedAnalyticsEvents,
  getKnownAnalyticsEvents,
  setAnalyticsXRayEnabled,
  useCapturedAnalyticsEvents,
} from 'sentry/utils/analytics/analyticsXRay';

import {type AreaRegion, scanAnalyticsAreas} from './areaScan';
import {OVERLAY_ATTRIBUTE, scanInteractiveElements, type ScanResult} from './handlerScan';

/**
 * Analytics XRay Mode
 *
 * Draws, on top of the live page:
 * - a badge on every interactive element whose handlers can emit a known
 *   analytics event, with the event keys on hover;
 * - a short flash on the element that emitted an event when it is clicked;
 * - a log of every event the page emitted, with its params.
 */

// The scan reads fibers and handler source for every interactive element, a
// few ms per run. Once a second keeps up with UI changes without a mutation
// observer; positions are re-measured more often on scroll and resize.
const SCAN_INTERVAL_MS = 1000;
const FLASH_DURATION_MS = 3000;

// Navigation items emit on every click and would badge the whole sidebar.
const NAVIGATION_PREFIX = 'navigation.';

// Param keys that can carry user-typed or customer data. Masked until the
// viewer asks, because the overlay is used while sharing screens.
const SENSITIVE_PARAM =
  /email|query|search|text|title|value|url|href|message|comment|name/i;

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

function measure(results: ScanResult[], hideNavigation: boolean): Marker[] {
  const markers: Marker[] = [];
  for (const {el, keys} of results) {
    const shown = hideNavigation
      ? keys.filter(key => !key.startsWith(NAVIGATION_PREFIX))
      : keys;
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

function isFromOverlay(event: CapturedAnalyticsEvent) {
  return !!event.target?.closest(`[${OVERLAY_ATTRIBUTE}]`);
}

function describeTarget(target: Element | null) {
  if (!target) {
    return t('No interaction (effect, timer or request)');
  }
  const component = target
    .closest('[data-sentry-component]')
    ?.getAttribute('data-sentry-component');
  const label =
    target.closest('[aria-label]')?.getAttribute('aria-label') ??
    target.textContent?.trim().slice(0, 40);
  return [component, label].filter(Boolean).join(' · ');
}

function maskParams(params: Record<string, unknown>) {
  return Object.fromEntries(
    Object.entries(params).map(([key, value]) => [
      key,
      SENSITIVE_PARAM.test(key) && value !== undefined && value !== null ? '•••' : value,
    ])
  );
}

export function AnalyticsXRayOverlay() {
  const events = useCapturedAnalyticsEvents();
  const [scan, setScan] = useState<ScanResult[]>([]);
  const [markers, setMarkers] = useState<Marker[]>([]);
  const [areas, setAreas] = useState<AreaRegion[]>([]);
  const [hideNavigation, setHideNavigation] = useState(true);
  const [showAreas, setShowAreas] = useState(true);
  const [hovered, setHovered] = useState<Element | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    function runScan() {
      setScan(scanInteractiveElements(new Set(getKnownAnalyticsEvents().keys())));
      setNow(Date.now());
    }
    runScan();
    const intervalId = window.setInterval(runScan, SCAN_INTERVAL_MS);
    return () => window.clearInterval(intervalId);
  }, []);

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect -- positions come from layout, which only exists outside render
    setMarkers(measure(scan, hideNavigation));
    setAreas(showAreas ? scanAnalyticsAreas() : []);

    let rafId: number | null = null;
    function scheduleMeasure() {
      if (rafId !== null) {
        return;
      }
      rafId = window.requestAnimationFrame(() => {
        rafId = null;
        setMarkers(measure(scan, hideNavigation));
        setAreas(showAreas ? scanAnalyticsAreas() : []);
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
  }, [scan, hideNavigation, showAreas]);

  useEffect(() => {
    // The overlay itself never takes pointer events, so hover is read from the
    // page: the marker whose element contains the pointer target is "hovered".
    function onPointerOver(event: PointerEvent) {
      const target = event.target instanceof Element ? event.target : null;
      setHovered(target);
    }
    document.addEventListener('pointerover', onPointerOver, true);
    return () => document.removeEventListener('pointerover', onPointerOver, true);
  }, []);

  const knownEvents = getKnownAnalyticsEvents();
  const visibleEvents = events.filter(event => !isFromOverlay(event));
  const hoveredMarker = hovered
    ? markers.find(marker => marker.el.contains(hovered))
    : undefined;
  const flashes = groupFlashes(
    visibleEvents.filter(
      event => event.target?.isConnected && now - event.time < FLASH_DURATION_MS
    )
  );

  return createPortal(
    <Fragment>
      <Layer>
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
      </Layer>
      <AnalyticsXRayLogPanel
        events={visibleEvents}
        markerCount={markers.length}
        areaCount={areas.length}
        hideNavigation={hideNavigation}
        onToggleNavigation={() => setHideNavigation(value => !value)}
        showAreas={showAreas}
        onToggleAreas={() => setShowAreas(value => !value)}
      />
    </Fragment>,
    document.body
  );
}

function AnalyticsXRayLogPanel({
  areaCount,
  events,
  markerCount,
  hideNavigation,
  onToggleAreas,
  onToggleNavigation,
  showAreas,
}: {
  areaCount: number;
  events: CapturedAnalyticsEvent[];
  hideNavigation: boolean;
  markerCount: number;
  onToggleAreas: () => void;
  onToggleNavigation: () => void;
  showAreas: boolean;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [revealedId, setRevealedId] = useState<number | null>(null);

  return (
    <Panel {...{[OVERLAY_ATTRIBUTE]: ''}} aria-label={t('Analytics XRay')}>
      <PanelHeader>
        <Flex align="center" justify="between" gap="sm">
          <Stack>
            <Text bold size="sm">
              {t('Analytics XRay')}
            </Text>
            <Text size="xs" variant="muted">
              {tn('%s element labelled', '%s elements labelled', markerCount)}
              {showAreas ? ` · ${tn('%s area', '%s areas', areaCount)}` : null}
              {' · '}
              {tn('%s event', '%s events', events.length)}
            </Text>
          </Stack>
          <Flex gap="xs">
            <Button size="xs" onClick={onToggleAreas}>
              {showAreas ? t('Hide areas') : t('Show areas')}
            </Button>
            <Button size="xs" onClick={onToggleNavigation}>
              {hideNavigation ? t('Show nav') : t('Hide nav')}
            </Button>
            <Button size="xs" onClick={clearCapturedAnalyticsEvents}>
              {t('Clear')}
            </Button>
            <Button size="xs" onClick={() => setCollapsed(value => !value)}>
              {collapsed ? t('Expand') : t('Collapse')}
            </Button>
            <Button size="xs" onClick={() => setAnalyticsXRayEnabled(false)}>
              {t('Close')}
            </Button>
          </Flex>
        </Flex>
      </PanelHeader>
      {!collapsed && (
        <PanelBody>
          {events.length === 0 && (
            <Text as="p" size="xs" variant="muted">
              {t('No events yet. Interact with the page, or hover a badge.')}
            </Text>
          )}
          {events.map(event => {
            const isRevealed = revealedId === event.id;
            return (
              <EventRow key={event.id}>
                <RowSummary>
                  <Flex gap="xs" align="center" wrap="wrap">
                    <SourceChip kind={event.target ? 'fired' : 'other'}>
                      {event.target ? t('click') : t('other')}
                    </SourceChip>
                    <Text size="xs" bold monospace>
                      {event.eventKey}
                    </Text>
                    <Text size="xs" variant="muted">
                      {event.eventName ? `"${event.eventName}"` : t('Reload only')}
                    </Text>
                  </Flex>
                  <Text size="xs" variant="muted">
                    {describeTarget(event.target)}
                  </Text>
                </RowSummary>
                <Stack gap="xs">
                  <Params>
                    {JSON.stringify(
                      isRevealed ? event.params : maskParams(event.params),
                      null,
                      2
                    )}
                  </Params>
                  <div>
                    <Button
                      size="xs"
                      onClick={() => setRevealedId(isRevealed ? null : event.id)}
                    >
                      {isRevealed ? t('Mask values') : t('Show values')}
                    </Button>
                  </div>
                </Stack>
              </EventRow>
            );
          })}
        </PanelBody>
      )}
    </Panel>
  );
}

type MarkerKind = 'badge' | 'fired' | 'other';

const MARKER_COLOR = {badge: 'promotion', fired: 'success', other: 'warning'} as const;

const Layer = styled('div')`
  position: fixed;
  inset: 0;
  /* Below the command palette modal, which must stay usable to turn this off. */
  z-index: ${p => p.theme.zIndex.modal - 2};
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

const Panel = styled('section')`
  position: fixed;
  right: ${p => p.theme.space.md};
  bottom: ${p => p.theme.space.md};
  z-index: ${p => p.theme.zIndex.modal - 1};
  width: 480px;
  background: ${p => p.theme.tokens.background.primary};
  border: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: ${p => p.theme.radius.md};
  box-shadow: ${p => p.theme.shadow.high};
`;

const PanelHeader = styled('header')`
  padding: ${p => p.theme.space.sm} ${p => p.theme.space.md};
  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
`;

const PanelBody = styled('div')`
  max-height: 40vh;
  overflow: auto;
  padding: ${p => p.theme.space.sm} ${p => p.theme.space.md};
`;

const EventRow = styled('details')`
  padding: ${p => p.theme.space.xs} 0;
  border-bottom: 1px solid ${p => p.theme.tokens.border.secondary};
`;

const RowSummary = styled('summary')`
  cursor: pointer;
  list-style: none;
`;

const SourceChip = styled('span')<{kind: MarkerKind}>`
  padding: 0 ${p => p.theme.space.xs};
  border-radius: ${p => p.theme.radius.xs};
  background: ${p => p.theme.tokens.graphics[MARKER_COLOR[p.kind]].vibrant};
  color: ${p => p.theme.tokens.content.onVibrant.light};
  font-size: ${p => p.theme.font.size.xs};
`;

const Params = styled('pre')`
  margin: 0;
  padding: ${p => p.theme.space.sm};
  background: ${p => p.theme.tokens.background.secondary};
  border-radius: ${p => p.theme.radius.sm};
  font-size: ${p => p.theme.font.size.xs};
  white-space: pre-wrap;
  word-break: break-word;
`;
