import {Button, ButtonBar} from '@sentry/scraps/button';

import {t} from 'sentry/locale';

interface TraceExpandCollapseAllButtonsProps {
  disabled: boolean;
  onCollapseAll: () => void;
  onExpandAll: () => void;
}

export function TraceExpandCollapseAllButtons(props: TraceExpandCollapseAllButtonsProps) {
  return (
    <ButtonBar alignSelf="start">
      <Button size="xs" disabled={props.disabled} onClick={props.onExpandAll}>
        {t('Expand All')}
      </Button>
      <Button size="xs" disabled={props.disabled} onClick={props.onCollapseAll}>
        {t('Collapse All')}
      </Button>
    </ButtonBar>
  );
}
