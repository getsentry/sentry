import {
  generateWidgetsAfterCompaction,
  getDefaultWidgetHeight,
} from 'sentry/views/dashboards/layoutUtils';
import type {Widget} from 'sentry/views/dashboards/types';

export function enforceLayoutMinHeight(
  widgets: Widget[],
  shouldEnforce: (widget: Widget) => boolean = () => true
): Widget[] {
  return generateWidgetsAfterCompaction(
    widgets.map(widget => {
      if (!widget.layout || !shouldEnforce(widget)) {
        return widget;
      }

      const minH = getDefaultWidgetHeight(widget.displayType);
      return {
        ...widget,
        layout: {...widget.layout, h: Math.max(widget.layout.h, minH), minH},
      };
    })
  );
}
