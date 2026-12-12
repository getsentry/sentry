import {useCallback, useMemo} from 'react';

import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';
import {
  applyQueryParamsUpdates,
  loadQueryParamsFromLocation,
} from 'sentry/utils/url/queryParamsFromLocation';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {useQueryParamsMode} from 'sentry/views/explore/queryParams/context';
import {getTargetWithReadableQueryParams} from 'sentry/views/explore/spans/spansQueryParams';

export enum Tab {
  SPAN = 'span',
  TRACE = 'trace',
  ATTRIBUTE_BREAKDOWNS = 'attribute_breakdowns',
}

const TAB_QUERY_PARSERS = {table: parseAsScalar};

export function useTab(): [Mode | Tab, (tab: Mode | Tab) => void] {
  const location = useLocation();
  const navigate = useNavigate();
  const mode = useQueryParamsMode();

  const {table} = loadQueryParamsFromLocation(TAB_QUERY_PARSERS, location);

  const tab: Mode | Tab = useMemo(() => {
    // HACK: This is pretty gross but to not break anything in the
    // short term, we avoid introducing/removing any fields on the
    // query. So we continue using the existing `mode` value and
    // coalesce it with the `tab` value` to create a single tab.
    if (mode === Mode.AGGREGATE) {
      return Mode.AGGREGATE;
    }

    if (table === 'trace') {
      return Tab.TRACE;
    }
    if (table === 'attribute_breakdowns') {
      return Tab.ATTRIBUTE_BREAKDOWNS;
    }

    return Tab.SPAN;
  }, [table, mode]);

  const setTab = useCallback(
    (newTab: Mode | Tab) => {
      const target = getTargetWithReadableQueryParams(location, {
        mode: newTab === Mode.AGGREGATE ? Mode.AGGREGATE : Mode.SAMPLES,
      });

      navigate(
        applyQueryParamsUpdates(TAB_QUERY_PARSERS, target, {
          table:
            newTab === Tab.TRACE
              ? 'trace'
              : newTab === Tab.ATTRIBUTE_BREAKDOWNS
                ? 'attribute_breakdowns'
                : null,
        })
      );
    },
    [location, navigate]
  );

  return [tab, setTab];
}
