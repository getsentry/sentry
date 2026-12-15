import {useEffect, useState} from 'react';
import {createPortal} from 'react-dom';
import styled from '@emotion/styled';

import {t} from 'sentry/locale';

import {type AreaRegion, scanAnalyticsAreas} from './areaScan';

/**
 * Analytics XRay Mode: draws a dashed outline, labelled with its full name,
 * around each mounted `<AnalyticsArea>`. The layer takes no pointer events, so
 * the page stays usable underneath.
 */

// Areas mount and unmount as the user navigates; a rescan once a second keeps
// up without a mutation observer. Scroll and resize re-measure sooner.
const SCAN_INTERVAL_MS = 1000;

export function AnalyticsXRayOverlay() {
  const [areas, setAreas] = useState<AreaRegion[]>([]);

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect -- positions come from layout, which only exists outside render
    setAreas(scanAnalyticsAreas());
    const intervalId = window.setInterval(
      () => setAreas(scanAnalyticsAreas()),
      SCAN_INTERVAL_MS
    );

    let rafId: number | null = null;
    function scheduleMeasure() {
      if (rafId !== null) {
        return;
      }
      rafId = window.requestAnimationFrame(() => {
        rafId = null;
        setAreas(scanAnalyticsAreas());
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
  }, []);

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
    </Layer>,
    document.body
  );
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
