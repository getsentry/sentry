import {Button, ButtonBar} from '@sentry/scraps/button';

import {t} from 'sentry/locale';

interface TraceExpandCollapseAllButtonsProps {
  onCollapseAll: () => void;
  onExpandAll: () => void;
  /**
   * Toggling every row of a very large trace blocks the page for too long.
   */
  disabled?: boolean;
}

export function TraceExpandCollapseAllButtons(props: TraceExpandCollapseAllButtonsProps) {
  const tooltipProps = props.disabled
    ? {
        title: t(
          'This trace has too many spans to expand or collapse all at once. Expand rows one at a time instead.'
        ),
      }
    : undefined;

  return (
    <ButtonBar alignSelf="start" size="xs">
      <Button
        disabled={props.disabled}
        tooltipProps={tooltipProps}
        onClick={props.onExpandAll}
      >
        {t('Expand All')}
      </Button>
      <Button
        disabled={props.disabled}
        tooltipProps={tooltipProps}
        onClick={props.onCollapseAll}
      >
        {t('Collapse All')}
      </Button>
    </ButtonBar>
  );
}
