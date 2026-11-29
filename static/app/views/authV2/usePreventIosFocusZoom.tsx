import {useEffect} from 'react';

function isIos() {
  // iPadOS reports a desktop Mac user agent, so it is told apart by touch support.
  return (
    /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    (navigator.userAgent.includes('Macintosh') && navigator.maxTouchPoints > 1)
  );
}

/**
 * iOS Safari zooms the page when a field with text smaller than 16px gets focus.
 * `maximum-scale=1` stops that zoom, and iOS still lets people pinch-zoom. It is
 * iOS-only because other mobile browsers, such as Chrome on Android, also block
 * pinch-zoom with it.
 */
export function usePreventIosFocusZoom() {
  useEffect(() => {
    const viewport = document.querySelector<HTMLMetaElement>('meta[name="viewport"]');
    if (!viewport || !isIos()) {
      return;
    }

    const originalContent = viewport.content;
    viewport.content = `${originalContent}, maximum-scale=1`;

    return () => {
      viewport.content = originalContent;
    };
  }, []);
}
