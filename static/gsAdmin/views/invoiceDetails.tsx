import {useQueryClient, useQuery} from '@tanstack/react-query';

import {Tag, type TagProps} from '@sentry/scraps/badge';
import {DateTime} from '@sentry/scraps/dateTime';
import {DescriptionList} from '@sentry/scraps/descriptionList';
import {Link} from '@sentry/scraps/link';
import {toast} from '@sentry/scraps/toast';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {ResultTable, ResultTableRowHeader} from 'sentry/components/resultTable';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getCells} from 'sentry/utils/cells';
import {downloadFromHref} from 'sentry/utils/downloadFromHref';
import {useApi} from 'sentry/utils/useApi';
import {useParams} from 'sentry/utils/useParams';

import {openAdminConfirmModal} from 'admin/components/adminConfirmationModal';
import {DetailLabel} from 'admin/components/detailLabel';
import {DetailsContainer} from 'admin/components/detailsContainer';
import {DetailsPage} from 'admin/components/detailsPage';
import {isBillingAdmin, prettyDate} from 'admin/utils';
import type {Invoice, InvoiceItem} from 'getsentry/types';
import {InvoiceStatus} from 'getsentry/types';

const ERR_MESSAGE = 'There was an internal error updating this invoice';

export function InvoiceDetails() {
  const {invoiceId, region} = useParams<{invoiceId: string; region: string}>();
  const cellInfo = getCells().find(c => c.name.toLowerCase() === region.toLowerCase());
  const api = useApi({persistInFlight: true});
  const queryClient = useQueryClient();

  const queryOptions = apiOptions.as<Invoice>()(
    '/_admin/cells/$region/admin-invoices/$invoiceId/',
    {path: {region, invoiceId}, host: cellInfo ? cellInfo.locality_url : '', staleTime: 0}
  );

  const {data: invoice, isPending, isError, refetch} = useQuery(queryOptions);

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  const {customer} = invoice;
  const isDeleted = customer.isDeleted;

  const updateCache = (updatedInvoice: Invoice) => {
    queryClient.setQueryData(queryOptions.queryKey, previous => ({
      ...previous,
      headers: previous?.headers ?? {},
      json: updatedInvoice,
    }));
  };

  const handleClose = async () => {
    try {
      const updatedInvoice = await api.requestPromise(
        `/_admin/cells/${region}/invoices/${invoiceId}/close/`,
        {method: 'PUT', host: cellInfo ? cellInfo.locality_url : ''}
      );
      updateCache(updatedInvoice);
      toast.success('Invoice has been closed');
    } catch {
      toast.error(ERR_MESSAGE);
    }
  };

  const handleDownloadPdf = () => {
    // The receipt renders on the cell that owns the invoice, and the response
    // carries its own Content-Disposition filename, so the name passed here only
    // applies to a same-origin (dev) download.
    downloadFromHref(
      `sentry-invoice-${invoiceId}.pdf`,
      `${cellInfo ? cellInfo.locality_url : ''}/api/0/_admin/cells/${region}/payments/${invoiceId}/pdf/`
    );
  };

  const handleRetry = async () => {
    try {
      const updatedInvoice = await api.requestPromise(
        `/customers/${customer.slug}/invoices/${invoiceId}/retry-payment/`,
        {method: 'PUT'}
      );
      updateCache(updatedInvoice);
      toast.success('Payment will be retried');
    } catch {
      toast.error(ERR_MESSAGE);
    }
  };

  const getItemDescription = (item: InvoiceItem) => {
    if (item.description) {
      return item.description;
    }

    const {plan, period} = item.data ?? {};

    if (item.type === 'subscription') {
      if (!plan) {
        return 'Unlabeled item';
      }
      if (!period) {
        return `${plan.name} subscription`;
      }
      const from = prettyDate(period.start * 1000);
      const until = prettyDate(period.end * 1000);

      return `${plan.name} subscription from ${from} until ${until}`;
    }

    return 'Unlabeled item';
  };

  const invoiceStatus = invoice.isPaid
    ? InvoiceStatus.PAID
    : invoice.isClosed
      ? InvoiceStatus.CLOSED
      : InvoiceStatus.AWAITING_PAYMENT;

  const invoiceStatusTagType: Record<InvoiceStatus, TagProps['variant']> = {
    [InvoiceStatus.PAID]: 'success',
    [InvoiceStatus.CLOSED]: 'danger',
    [InvoiceStatus.AWAITING_PAYMENT]: 'warning',
  };

  const overviewPanel = (
    <DetailsContainer>
      <DescriptionList gap="md">
        <DetailLabel title="Customer">
          {customer.isDeleted ? (
            <span>
              {customer.slug ?? customer.id} <small>(deleted)</small>
            </span>
          ) : (
            <Link to={`/_admin/customers/${customer.slug}/`}>{customer.name}</Link>
          )}
        </DetailLabel>
        <DetailLabel title="Status">
          <Tag variant={invoiceStatusTagType[invoiceStatus]}>{invoiceStatus}</Tag>
        </DetailLabel>
        <DetailLabel title="Date Created">{prettyDate(invoice.dateCreated)}</DetailLabel>
        <DetailLabel title="Amount">
          ${(invoice.amount / 100).toLocaleString()}
        </DetailLabel>
        <DetailLabel title="Charge Attempts">
          {invoice.chargeAttempts === null
            ? 'n/a'
            : invoice.chargeAttempts.toLocaleString()}
          {invoice.nextChargeAttempt && (
            <div>
              <small>next attempt on {prettyDate(invoice.nextChargeAttempt)}</small>
            </div>
          )}
        </DetailLabel>
      </DescriptionList>
      <DescriptionList gap="md">
        <DetailLabel title="ID">{invoice.id}</DetailLabel>
        <DetailLabel title="Effective At">
          {invoice.effectiveAt ? prettyDate(invoice.effectiveAt) : 'n/a'}
        </DetailLabel>
      </DescriptionList>
    </DetailsContainer>
  );

  const invoiceTable = (
    <ResultTable>
      <thead>
        <tr>
          <th>Item</th>
          <th style={{width: 150, textAlign: 'right'}}>Amount</th>
        </tr>
      </thead>
      <tbody>
        {invoice.items.map((item, num) => (
          <tr key={num}>
            <ResultTableRowHeader>{getItemDescription(item)}</ResultTableRowHeader>
            <td data-label="Amount" style={{textAlign: 'right'}}>
              ${(item.amount / 100).toLocaleString()}
            </td>
          </tr>
        ))}
      </tbody>
    </ResultTable>
  );

  const chargesTable = (
    <ResultTable>
      <thead>
        <tr>
          <th>Charge</th>
          <th style={{width: 150, textAlign: 'center'}}>Stripe ID</th>
          <th style={{width: 150, textAlign: 'center'}}>Status</th>
          <th style={{width: 100, textAlign: 'center'}}>Card</th>
          <th style={{width: 150, textAlign: 'right'}}>Amount</th>
        </tr>
      </thead>
      <tbody>
        {invoice.charges.map(row => (
          <tr key={row.id}>
            <ResultTableRowHeader>
              <DateTime date={row.dateCreated} />
            </ResultTableRowHeader>
            <td data-label="Stripe ID" style={{textAlign: 'center'}}>
              {row.stripeID ? (
                <a href={`https://dashboard.stripe.com/charges/${row.stripeID}`}>
                  {row.stripeID}
                </a>
              ) : (
                'n/a'
              )}
            </td>
            <td data-label="Status" style={{textAlign: 'center'}}>
              {row.isPaid ? (
                <Tag variant="success">Paid</Tag>
              ) : (
                <Tag variant="danger">{row.failureCode}</Tag>
              )}
            </td>
            <td data-label="Card" style={{textAlign: 'center'}}>
              {row.cardLast4 ? `··· ${row.cardLast4}` : 'n/a'}
            </td>
            <td data-label="Amount" style={{textAlign: 'right'}}>
              ${(row.amount / 100).toLocaleString()}
              <br />
              {row.isRefunded && (
                <small>({(row.amountRefunded / 100).toLocaleString()} refunded)</small>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </ResultTable>
  );

  return (
    <DetailsPage
      rootName="Invoices"
      name={invoice.id}
      actions={[
        {
          key: 'closeInvoice',
          name: 'Close Invoice',
          help: 'Close this invoice and prevent charging it.',
          disabled: isDeleted || invoice.isClosed || !isBillingAdmin(),
          disabledReason: isDeleted
            ? 'Organization is deleted'
            : invoice.isClosed
              ? 'Invoice is already closed'
              : 'Requires billing admin permission',
          onAction: () =>
            openAdminConfirmModal({
              header: 'Close Invoice',
              modalSpecificContent: 'Close this invoice and prevent charging it.',
              onConfirm: handleClose,
            }),
        },

        {
          key: 'retryPayment',
          name: 'Retry Payment',
          help: 'Schedule to retry payment on this invoice.',
          disabled: isDeleted || invoice.isPaid || !isBillingAdmin(),
          disabledReason: isDeleted
            ? 'Organization is deleted'
            : invoice.isPaid
              ? 'Invoice is paid'
              : 'Requires billing admin permission',
          onAction: () =>
            openAdminConfirmModal({
              header: 'Retry Payment',
              modalSpecificContent: 'Schedule to retry payment on this invoice.',
              onConfirm: handleRetry,
            }),
        },

        {
          key: 'downloadPdf',
          name: 'Download PDF',
          help: 'Download the invoice receipt as a PDF.',
          // Deliberately available for deleted organizations: the receipt is
          // rendered from billing records, which outlive the organization.
          onAction: handleDownloadPdf,
        },
      ]}
      sections={[
        {content: overviewPanel},
        {noPadding: true, content: invoiceTable},
        {noPadding: true, name: 'Charges', content: chargesTable},
      ]}
    />
  );
}
