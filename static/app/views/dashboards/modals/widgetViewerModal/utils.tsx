import {createSerializer, parseAsInteger, parseAsString} from 'nuqs';

import {parseAsRawList} from 'sentry/utils/url/parseAsRawList';
import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';

export const widgetViewerParsers = {
  sort: parseAsScalar,
  query: parseAsInteger,
  legend: parseAsString,
  page: parseAsInteger,
  cursor: parseAsScalar,
  width: parseAsRawList,
  viewerStart: parseAsScalar,
  viewerEnd: parseAsScalar,
};

export const serializeWidgetViewer = createSerializer(widgetViewerParsers);

export function isWidgetViewerPath(pathname: string) {
  return pathname.match(/\/widget\/\d+\/$/);
}
