import {Button, ButtonBar} from '@sentry/scraps/button';

import {t} from 'sentry/locale';

interface TraceExpandCollapseAllButtonsProps {
  onCollapseAll: () => void;
  onExpandAll: () => void;
}

export function TraceExpandCollapseAllButtons(props: TraceExpandCollapseAllButtonsProps) {
  return (
    <ButtonBar alignSelf="start">
      <Button size="xs" onClick={props.onExpandAll}>
        {t('Expand All')}
      </Button>
      <Button size="xs" onClick={props.onCollapseAll}>
        {t('Collapse All')}
      </Button>
    </ButtonBar>
  );
}
