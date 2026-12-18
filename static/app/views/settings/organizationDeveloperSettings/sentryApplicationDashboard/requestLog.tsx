import {useMemo, useState} from 'react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {useQuery} from '@tanstack/react-query';
import memoize from 'lodash/memoize';

import {Button, ButtonBar} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {DateTime} from '@sentry/scraps/dateTime';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Switch} from '@sentry/scraps/switch';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {sentryAppWebhookRequestsApiOptions} from 'sentry/actionCreators/sentryApps';
import {InteractionStateLayer} from 'sentry/components/interactionStateLayer/interactionStateLayer';
import {LoadingError} from 'sentry/components/loadingError';
import {PerformanceDuration} from 'sentry/components/performanceDuration';
import {t} from 'sentry/locale';
import type {SentryApp, SentryAppSchemaIssueLink} from 'sentry/types/integrations';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';
import {granularWebhookEvents} from 'sentry/views/settings/organizationDeveloperSettings/constants';

import {useRequestLogDetailsDrawer} from './requestLogDetails';
import {ResponseCode} from './responseCode';
import {getWebhookSubjectLabel, WebhookSubject} from './webhookSubjects';

const REQUEST_COLUMNS: TableColumnConfig[] = [
  {key: 'time', width: '1fr'},
  {key: 'statusCode', width: '0.5fr'},
  {key: 'organization', width: '1fr'},
  {key: 'eventType', width: '1fr'},
  {key: 'subjectType', width: '0.75fr'},
  {key: 'subjectId', width: '1fr'},
  {key: 'duration', width: '0.5fr'},
];

const INTERNAL_REQUEST_COLUMNS = REQUEST_COLUMNS.filter(
  column => column.key !== 'organization'
);

const ALL_EVENTS = t('All Events');
const MAX_PER_PAGE = 10;
const EMPTY_VALUE = '—';

const componentHasSelectUri = (issueLinkComponent: SentryAppSchemaIssueLink): boolean => {
  const hasSelectUri = (fields: any[]): boolean =>
    fields.some(field => field.type === 'select' && 'uri' in field);

  const createHasSelectUri =
    hasSelectUri(issueLinkComponent.create.required_fields) ||
    hasSelectUri(issueLinkComponent.create.optional_fields || []);

  const linkHasSelectUri =
    hasSelectUri(issueLinkComponent.link.required_fields) ||
    hasSelectUri(issueLinkComponent.link.optional_fields || []);

  return createHasSelectUri || linkHasSelectUri;
};

const getEventTypes = memoize((app: SentryApp) => {
  // TODO(nola): ideally this would be kept in sync with EXTENDED_VALID_EVENTS on the backend

  let issueLinkEvents: string[] = [];
  const issueLinkComponent = (app.schema.elements || []).find(
    element => element.type === 'issue-link'
  );
  if (issueLinkComponent) {
    issueLinkEvents = ['external_issue.created', 'external_issue.linked'];
    if (componentHasSelectUri(issueLinkComponent)) {
      issueLinkEvents.push('select_options.requested');
    }
  }

  const events = [
    ALL_EVENTS,
    // Internal apps don't have installation webhooks
    ...(app.status === 'internal'
      ? []
      : ['installation.created', 'installation.deleted']),
    ...granularWebhookEvents(app.webhookEvents),
    ...(app.isAlertable
      ? [
          'event_alert.triggered',
          'metric_alert.open',
          'metric_alert.resolved',
          'metric_alert.critical',
          'metric_alert.warning',
        ]
      : []),
    ...issueLinkEvents,
  ];

  return events;
});

interface RequestLogProps {
  app: SentryApp;
}

export function RequestLog({app}: RequestLogProps) {
  const organization = useOrganization();
  const [currentPage, setCurrentPage] = useState(0);
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [eventType, setEventType] = useState(ALL_EVENTS);

  const {slug, status} = app;
  const isInternal = status === 'internal';
  const openDetails = useRequestLogDetailsDrawer({isInternal, organization});

  const {
    data: requests = [],
    isPending,
    isError,
  } = useQuery(
    sentryAppWebhookRequestsApiOptions({
      appSlug: slug,
      eventType: eventType === ALL_EVENTS ? undefined : eventType,
      errorsOnly: errorsOnly || undefined,
    })
  );

  const currentRequests = useMemo(
    () => requests.slice(currentPage * MAX_PER_PAGE, (currentPage + 1) * MAX_PER_PAGE),
    [currentPage, requests]
  );

  const hasNextPage = (currentPage + 1) * MAX_PER_PAGE < requests.length;
  const hasPrevPage = currentPage > 0;

  const handleChangeEventType = (newEventType: string) => {
    setEventType(newEventType);
    setCurrentPage(0);
  };

  const handleChangeErrorsOnly = () => {
    setErrorsOnly(!errorsOnly);
    setCurrentPage(0);
  };

  return (
    <Stack gap="xl">
      <Stack gap="md">
        <Heading as="h5">{t('Request Log')}</Heading>

        <Text>
          {t(
            'This log shows the status of any outgoing webhook requests from Sentry to your integration.'
          )}
        </Text>

        <Flex align="center" gap="2xl">
          <CompactSelect
            trigger={triggerProps => (
              <OverlayTrigger.Button {...triggerProps}>{eventType}</OverlayTrigger.Button>
            )}
            value={eventType}
            options={getEventTypes(app).map(type => ({value: type, label: type}))}
            onChange={opt => handleChangeEventType(opt?.value)}
          />

          <Flex as="label" align="center" gap="md" marginBottom="0">
            <Text>{t('Errors Only')}</Text>
            <Switch checked={errorsOnly} onChange={handleChangeErrorsOnly} />
          </Flex>
        </Flex>
      </Stack>

      {isError ? (
        <LoadingError />
      ) : (
        <Table
          columns={isInternal ? INTERNAL_REQUEST_COLUMNS : REQUEST_COLUMNS}
          header={
            <Table.HeaderRow>
              <Table.HeaderCell>{t('Time')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Status Code')}</Table.HeaderCell>
              {!isInternal && <Table.HeaderCell>{t('Organization')}</Table.HeaderCell>}
              <Table.HeaderCell>{t('Event Type')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Subject Type')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Subject ID')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Duration')}</Table.HeaderCell>
            </Table.HeaderRow>
          }
        >
          {isPending && <Table.Loading />}

          {!isPending && currentRequests.length === 0 && (
            <Table.Empty>{t('No requests found in the last 30 days.')}</Table.Empty>
          )}

          {!isPending &&
            currentRequests.map((request, idx) => (
              <Table.Row
                key={currentPage * MAX_PER_PAGE + idx}
                data-test-id="request-item"
              >
                <Table.RowCell>
                  <RowButton
                    aria-label={t('View request details')}
                    onClick={() => openDetails(request)}
                  >
                    <InteractionStateLayer />
                    <Text>
                      <DateTime
                        date={request.date}
                        year="always"
                        precision="second"
                        showTimezone
                      />
                    </Text>
                  </RowButton>
                </Table.RowCell>
                <Table.RowCell>
                  <ResponseCode code={request.responseCode} />
                </Table.RowCell>
                {!isInternal && (
                  <Table.RowCell>
                    <Text ellipsis>{request.organization?.name}</Text>
                  </Table.RowCell>
                )}
                <Table.RowCell>
                  <Text ellipsis>{request.eventType}</Text>
                </Table.RowCell>
                <Table.RowCell>
                  <Text ellipsis>{getWebhookSubjectLabel(request.subjectType)}</Text>
                </Table.RowCell>
                <Table.RowCell>
                  <WebhookSubject
                    subjectType={request.subjectType}
                    subjectId={request.subjectId}
                    isInternal={isInternal}
                    organization={organization}
                    display="id"
                  />
                </Table.RowCell>
                <Table.RowCell>
                  {defined(request.durationMs) ? (
                    <PerformanceDuration milliseconds={request.durationMs} abbreviation />
                  ) : (
                    <Text>{EMPTY_VALUE}</Text>
                  )}
                </Table.RowCell>
              </Table.Row>
            ))}
        </Table>
      )}

      <Flex justify="end">
        <ButtonBar>
          <Button
            icon={<IconChevron direction="left" />}
            onClick={() => setCurrentPage(currentPage - 1)}
            disabled={!hasPrevPage}
            aria-label={t('Previous page')}
          />
          <Button
            icon={<IconChevron direction="right" />}
            onClick={() => setCurrentPage(currentPage + 1)}
            disabled={!hasNextPage}
            aria-label={t('Next page')}
          />
        </ButtonBar>
      </Flex>
    </Stack>
  );
}

const RowButton = styled('button')`
  ${Table.rowLinkStyle}

  background: none;
  border: none;
  text-align: left;
  color: inherit;
  font: inherit;
  flex-grow: 1;
`;
