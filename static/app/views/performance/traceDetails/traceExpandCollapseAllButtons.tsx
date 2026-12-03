import {Button, ButtonBar} from '@sentry/scraps/button';

import {t} from 'sentry/locale';

interface TraceExpandCollapseAllButtonsProps {
  onCollapseAll: () => void;
  onExpandAll: () => void;
}

export function TraceExpandCollapseAllButtons(props: TraceExpandCollapseAllButtonsProps) {
  return (
    <ButtonBar alignSelf="start" size="xs">
      <Button onClick={props.onExpandAll}>{t('Expand All')}</Button>
      <Button onClick={props.onCollapseAll}>{t('Collapse All')}</Button>
    </ButtonBar>
  );
}
