import {IconArrow} from '@sentry/icons/arrow';
import {IconGraph} from '@sentry/icons/graph';
import {IconGraphArea} from '@sentry/icons/graphArea';
import {IconGraphBar} from '@sentry/icons/graphBar';
import {IconMenu} from '@sentry/icons/menu';
import {IconNumber} from '@sentry/icons/number';

import {DisplayType} from 'sentry/views/dashboards/types';

export function getWidgetIcon(displayType: DisplayType): React.ReactNode {
  switch (displayType) {
    case DisplayType.TABLE:
      return <IconMenu />;
    case DisplayType.BIG_NUMBER:
      return <IconNumber />;
    case DisplayType.CATEGORICAL_BAR:
    case DisplayType.BAR:
      return <IconGraphBar />;
    case DisplayType.TOP_N:
      return <IconArrow />;
    case DisplayType.AREA:
      return <IconGraphArea />;
    case DisplayType.LINE:
    default:
      return <IconGraph />;
  }
}
