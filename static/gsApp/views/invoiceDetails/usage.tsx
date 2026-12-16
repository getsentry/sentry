import {useId, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Stack} from '@sentry/scraps/layout';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {DataCategory} from 'sentry/types/core';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {isRetryableRequestError} from 'sentry/utils/queryClientConfig';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';

import {formatUsageWithUnits} from 'getsentry/utils/billing';

/**
 * One category of a receipt's usage CSV.
 */
type InvoiceUsageCategory = {
  /**
   * A data category, such as `logBytes`, or a line item uid. A uid has no
   * units, so its usage shows as a count.
   */
  category: string;
  /** The label of the category's column in the usage CSV. */
  label: string;
  /** The accepted usage, in base units: bytes, milliseconds or a count. */
  usage: number;
  /**
   * The part of the accepted usage that trials and gifts covered, in the same
   * units. Responses from before the API sent it have none.
   */
  free?: number;
};

/**
 * The usage in a receipt's period: the period, and the categories of the
 * receipt's usage CSV in legacy's category order (the order of the Usage
 * History page). The table shows them in this order.
 */
type InvoiceUsage = {
  categories: InvoiceUsageCategory[];
  periodEnd: string;
  periodStart: string;
};

type Props = {
  invoiceId: string;
  /**
   * True while the receipt above loads. The usage request does not wait for
   * the receipt, but the section does: it never shows below the receipt's
   * spinner.
   */
  isReceiptLoading: boolean;
};

/**
 * The section that shows the usage table of the period that a receipt billed.
 * Renders nothing when the API has no usage table for the receipt, unless a
 * usage request failed first: then the section says that usage details are
 * not available.
 */
export function InvoiceDetailsUsage({invoiceId, isReceiptLoading}: Props) {
  const organization = useOrganization();
  const {data, error, failureCount, isError, isPending, refetch} = useQuery(
    apiOptions.as<InvoiceUsage>()(
      '/customers/$organizationIdOrSlug/invoices/$invoiceId/usage/',
      {
        path: {organizationIdOrSlug: organization.slug, invoiceId},
        // The usage of a billed period does not change. Static, unlike
        // Infinity, also keeps invalidateQueries() from refetching it.
        staleTime: 'static',
      }
    )
  );
  // True after you click Retry. The page mounts this component again for each
  // receipt, so a Retry does not carry over to the next receipt.
  const [retried, setRetried] = useState(false);

  if (isReceiptLoading) {
    return null;
  }
  if (isPending) {
    // The first request shows no spinner: for a receipt without usage, the
    // spinner would only go away again. A request after a failure shows the
    // section with a spinner: after Retry, or while the query retries a
    // failed request (failureCount counts its failed attempts).
    return retried || failureCount > 0 ? (
      <UsageSection>
        <LoadingIndicator />
      </UsageSection>
    ) : null;
  }
  if (isError) {
    // The API answers 404 when it has no usage table for the receipt: the
    // receipt billed no usage, or it is a platform receipt from before usage
    // snapshots. A first 404 shows nothing. When a failed request came before
    // the 404, the section may already show a spinner or an error box, so it
    // says that usage details are not available rather than go away.
    // failureCount counts this 404 too, so more than 1 means that an earlier
    // request failed.
    if (error instanceof RequestError && error.status === 404) {
      return retried || failureCount > 1 ? (
        <UsageSection>
          <Text>{t('Usage details are not available for this receipt.')}</Text>
        </UsageSection>
      ) : null;
    }
    return (
      <UsageSection>
        <LoadingError
          onRetry={
            isRetryableRequestError(error)
              ? () => {
                  setRetried(true);
                  refetch();
                }
              : undefined
          }
        />
      </UsageSection>
    );
  }
  return <InvoiceUsagePeriod usage={data} />;
}

const USAGE_COLUMNS: TableColumnConfig[] = [
  {key: 'category', width: '1fr'},
  {key: 'accepted', width: 'max-content'},
  {key: 'free', width: 'max-content'},
];

/**
 * The billed period, and the accepted usage of each category of the receipt's
 * usage CSV, with the part of it that trials and gifts covered.
 */
export function InvoiceUsagePeriod({usage}: {usage: InvoiceUsage}) {
  return (
    <UsageSection>
      <Text variant="muted">
        {moment(usage.periodStart).format('ll')} - {moment(usage.periodEnd).format('ll')}
      </Text>
      <Table
        columns={USAGE_COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Category')}</Table.HeaderCell>
            <Table.HeaderCell align="right">{t('Accepted')}</Table.HeaderCell>
            <Table.HeaderCell align="right">{t('Free')}</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        {usage.categories.map(row => {
          const format = (quantity: number) =>
            formatUsageWithUnits(quantity, row.category as DataCategory, {
              useUnitScaling: row.category === DataCategory.ATTACHMENTS,
            });
          return (
            <Table.Row key={row.category}>
              <Table.RowCell>{row.label}</Table.RowCell>
              <Table.RowCell justify="end">{format(row.usage)}</Table.RowCell>
              <Table.RowCell justify="end">
                {row.free === undefined ? '\u2014' : format(row.free)}
              </Table.RowCell>
            </Table.Row>
          );
        })}
      </Table>
    </UsageSection>
  );
}

function UsageSection({children}: {children: React.ReactNode}) {
  const headingId = useId();

  return (
    <Stack
      as="section"
      aria-labelledby={headingId}
      gap="xl"
      padding="xl"
      background="primary"
      borderColor="primary"
      radius="md"
    >
      <Heading as="h2" size="lg" id={headingId}>
        {t('Usage in this period')}
      </Heading>
      {children}
    </Stack>
  );
}
