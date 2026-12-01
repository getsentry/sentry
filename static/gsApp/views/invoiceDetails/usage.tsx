import {useId, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Stack} from '@sentry/scraps/layout';
import type {TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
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
  /** The category name, such as `log_bytes`, or a line item uid. */
  category: string;
  /** The label of the category's column in the usage CSV. */
  label: string;
  /** The accepted usage, in base units: bytes, milliseconds or a count. */
  usage: number;
};

/**
 * The usage that a receipt billed: its period, and the categories of its usage
 * CSV in the CSV's order.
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
 * Renders nothing without the invoice-usage-downloads feature, and nothing
 * when the API has no usage table for the receipt, unless a usage request
 * failed first: then the section says that usage details are not available.
 */
export function InvoiceDetailsUsage({invoiceId, isReceiptLoading}: Props) {
  const organization = useOrganization();
  const hasFeature = organization.features.includes('invoice-usage-downloads');
  const {data, error, failureCount, isError, isFetchedAfterMount, isPending, refetch} =
    useQuery({
      ...apiOptions.as<InvoiceUsage>()(
        '/customers/$organizationIdOrSlug/invoices/$invoiceId/usage/',
        {
          path: {organizationIdOrSlug: organization.slug, invoiceId},
          // The usage of a billed period does not change.
          staleTime: Infinity,
        }
      ),
      enabled: hasFeature,
    });
  // True after you click Retry. The page mounts this component again for each
  // receipt, so a Retry does not carry over to the next receipt.
  const [retried, setRetried] = useState(false);

  if (!hasFeature || isReceiptLoading) {
    return null;
  }
  if (isPending) {
    // The first request shows no spinner: for a receipt without usage, the
    // spinner would only go away again. A request after a failure shows the
    // section with a spinner: failureCount counts the failures before an
    // automatic retry, and isFetchedAfterMount is true after Retry. Not
    // errorUpdateCount: the query cache keeps it, so a second visit to a 404
    // receipt would show a spinner.
    return failureCount > 0 || isFetchedAfterMount ? (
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
      return retried || failureCount > 1 ? <InvoiceUsageNotAvailable /> : null;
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
];

/**
 * The billed period, and the accepted usage of each category of the receipt's
 * usage CSV.
 */
export function InvoiceUsagePeriod({usage}: {usage: InvoiceUsage}) {
  return (
    <UsageSection>
      <Text variant="muted">
        {moment(usage.periodStart).format('ll')} - {moment(usage.periodEnd).format('ll')}
      </Text>
      <SimpleTable
        columns={USAGE_COLUMNS}
        header={
          <SimpleTable.HeaderRow>
            <SimpleTable.HeaderCell>{t('Category')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell align="right">{t('Accepted')}</SimpleTable.HeaderCell>
          </SimpleTable.HeaderRow>
        }
      >
        {usage.categories.map(row => (
          <SimpleTable.Row key={row.category}>
            <SimpleTable.RowCell>{row.label}</SimpleTable.RowCell>
            <SimpleTable.RowCell justify="end">{formatAccepted(row)}</SimpleTable.RowCell>
          </SimpleTable.Row>
        ))}
      </SimpleTable>
    </UsageSection>
  );
}

/**
 * The accepted usage in the units of its data category, as the Usage History
 * page shows it. A category that is not a data category, such as a line item
 * uid, shows a count.
 */
function formatAccepted({category, usage}: InvoiceUsageCategory): string {
  // The API sends category names such as `profile_duration_ui`, and the data
  // categories are camel case, such as `profileDurationUI`.
  const name = category.replaceAll('_', '').toLowerCase();
  const dataCategory = Object.values(DataCategory).find(c => c.toLowerCase() === name);
  if (dataCategory === undefined) {
    return usage.toLocaleString();
  }
  return formatUsageWithUnits(usage, dataCategory, {
    useUnitScaling: dataCategory === DataCategory.ATTACHMENTS,
  });
}

/**
 * The section of a receipt that has no usage table, after a usage request failed.
 */
export function InvoiceUsageNotAvailable() {
  return (
    <UsageSection>
      <Text>{t('Usage details are not available for this receipt.')}</Text>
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
      border="primary"
      radius="md"
    >
      <Heading as="h2" size="lg" id={headingId}>
        {t('Usage billed on this receipt')}
      </Heading>
      {children}
    </Stack>
  );
}
