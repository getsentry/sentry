import {useCallback} from 'react';
import {useQueryStates} from 'nuqs';

import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {useQueryParamsMode} from 'sentry/views/explore/queryParams/context';
import {TAB_QUERY_PARSERS} from 'sentry/views/explore/queryParams/parsers';

export enum Tab {
  SPAN = 'span',
  TRACE = 'trace',
  ATTRIBUTE_BREAKDOWNS = 'attribute_breakdowns',
}

export function useTab(): [Mode | Tab, (tab: Mode | Tab) => void] {
  const [{table}, setTabParams] = useQueryStates(TAB_QUERY_PARSERS, {history: 'push'});
  const mode = useQueryParamsMode();

  const tab =
    mode === Mode.AGGREGATE
      ? Mode.AGGREGATE
      : table === Tab.TRACE || table === Tab.ATTRIBUTE_BREAKDOWNS
        ? table
        : Tab.SPAN;

  const setTab = useCallback(
    (newTab: Mode | Tab) => {
      setTabParams({
        mode: newTab === Mode.AGGREGATE ? Mode.AGGREGATE : Mode.SAMPLES,
        table:
          newTab === Tab.TRACE || newTab === Tab.ATTRIBUTE_BREAKDOWNS ? newTab : null,
      });
    },
    [setTabParams]
  );

  return [tab, setTab];
}
