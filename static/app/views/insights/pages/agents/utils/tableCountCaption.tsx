import {tct} from 'sentry/locale';
import {parseCursor} from 'sentry/utils/cursor';

interface TableCountCaptionOptions {
  count: number | undefined;
  cursor: string | undefined;
  pageLength: number;
  /** The count stops here, so a count that reaches it shows as "10,000+". */
  maxCount?: number;
}

/**
 * Formats a caption such as "51-100 of 1,234". The offset in an events cursor counts
 * rows, unlike the page offsets that `useGetPaginationCaption` reads.
 */
export function getTableCountCaption({
  count,
  cursor,
  maxCount = Infinity,
  pageLength,
}: TableCountCaptionOptions): React.ReactNode {
  if (count === undefined || pageLength === 0) {
    return null;
  }
  const offset = parseCursor(cursor)?.offset ?? 0;
  const end = offset + pageLength;
  return tct('[start]-[end] of [total]', {
    start: (offset + 1).toLocaleString(),
    end: end.toLocaleString(),
    total:
      count >= maxCount
        ? `${maxCount.toLocaleString()}+`
        : // Rows can arrive between the table request and the count request.
          Math.max(count, end).toLocaleString(),
  });
}
