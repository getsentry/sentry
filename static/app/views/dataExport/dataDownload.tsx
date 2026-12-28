import {Fragment} from 'react';
import {useNavigate} from 'react-router';
import styled from '@emotion/styled';
import {IconDownload} from '@sentry/icons/download';
import {useQuery} from '@tanstack/react-query';

import {Button, LinkButton} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';

import {NotFound} from 'sentry/components/errors/notFound';
import {ExportQueryType} from 'sentry/components/exports/useDataExport';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {isAggregateField} from 'sentry/utils/discover/fields';
import {isNotFoundError, RequestError} from 'sentry/utils/requestError/requestError';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {stringifySearch} from 'sentry/utils/url/qs';
import {useParams} from 'sentry/utils/useParams';
import {AuthLayoutContent as Layout} from 'sentry/views/auth/layout';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {getLogsUrl} from 'sentry/views/explore/logs/utils';

export enum DownloadStatus {
  EARLY = 'EARLY',
  VALID = 'VALID',
  EXPIRED = 'EXPIRED',
}

interface ExploreQueryInfo {
  dataset: TraceItemDataset;
  field: string[];
  project: number[];
  query: string;
  sort: string[];
  caseInsensitive?: '1';
  end?: string;
  environment?: string[];
  equations?: string[];
  start?: string;
  statsPeriod?: string;
}

type BaseDownload = {
  checksum: string;
  dateCreated: string;
  id: number;
  status: DownloadStatus;
  user: {email: string; id: number; username: string};
  dateExpired?: string;
  dateFinished?: string;
  export_format?: 'csv' | 'jsonl';
};

type ExploreDownload = BaseDownload & {
  query: {
    info: ExploreQueryInfo;
    type: ExportQueryType.EXPLORE | ExportQueryType.TRACE_ITEM_FULL_EXPORT;
  };
};

type OtherDownload = BaseDownload & {
  query: {
    info: Record<PropertyKey, unknown>;
    type: Exclude<
      ExportQueryType,
      ExportQueryType.EXPLORE | ExportQueryType.TRACE_ITEM_FULL_EXPORT
    >;
  };
};

type Download = ExploreDownload | OtherDownload;

function ExpiredDownload({actionLink}: {actionLink: string}) {
  return (
    <Fragment>
      <Header>
        <h3>{t('This is awkward.')}</h3>
      </Header>
      <Body>
        <p>
          {t(
            "That link expired, so your download doesn't live here anymore. Just picked up one day and left town."
          )}
        </p>
        <p>
          {t(
            'Make a new one with your latest data. Your old download will never see it coming.'
          )}
        </p>
        <DownloadButton href={actionLink} variant="primary">
          {t('Start a New Download')}
        </DownloadButton>
      </Body>
    </Fragment>
  );
}

function OpenInButton({
  onOpenInDiscover,
  onOpenInExplore,
  type,
}: {
  onOpenInDiscover: () => void;
  onOpenInExplore: () => void;
  type: Download['query']['type'];
}) {
  // default to IssuesByTag because we don't want to
  // display this unless we're sure its a discover query
  if (
    type !== ExportQueryType.DISCOVER &&
    type !== ExportQueryType.EXPLORE &&
    type !== ExportQueryType.TRACE_ITEM_FULL_EXPORT
  ) {
    return null;
  }

  return (
    <Fragment>
      <p>{t('Need to make changes?')}</p>
      <Button
        variant="primary"
        onClick={type === ExportQueryType.DISCOVER ? onOpenInDiscover : onOpenInExplore}
      >
        {t('Open in Explore')}
      </Button>
      <br />
    </Fragment>
  );
}

function ValidDownload({
  dataExportId,
  download,
  onOpenInDiscover,
  onOpenInExplore,
  orgSlug,
}: {
  dataExportId: string;
  download: Download;
  onOpenInDiscover: () => void;
  onOpenInExplore: () => void;
  orgSlug: string;
}) {
  const {dateExpired, checksum, export_format} = download;
  const exportFormatLabel = export_format?.toUpperCase() ?? 'CSV';

  return (
    <Fragment>
      <Header>
        <h3>{t('All done.')}</h3>
      </Header>
      <Body>
        <p>{t("See, that wasn't so bad. Your data is all ready for download.")}</p>
        <LinkButton
          variant="primary"
          icon={<IconDownload />}
          href={resolveHostname(
            `/api/0/organizations/${orgSlug}/data-export/${dataExportId}/?download=true`
          )}
        >
          {t('Download %s', exportFormatLabel)}
        </LinkButton>
        <p>
          {t("That link won't last forever — it expires:")}
          <br />
          {dateExpired ? (
            <strong>
              <DateTime date={new Date(dateExpired)} />
            </strong>
          ) : null}
        </p>
        <OpenInButton
          onOpenInDiscover={onOpenInDiscover}
          onOpenInExplore={onOpenInExplore}
          type={download.query.type}
        />
        <p>
          <small>
            <strong>SHA1:{checksum}</strong>
          </small>
          <br />
          {tct('Need help verifying? [link].', {
            link: (
              <a
                href="https://docs.sentry.io/product/discover-queries/query-builder/#filter-by-table-columns"
                target="_blank"
                rel="noopener noreferrer"
              >
                {t('Check out our docs')}
              </a>
            ),
          })}
        </p>
      </Body>
    </Fragment>
  );
}

export default function DataDownload() {
  const {dataExportId, orgId: orgSlug} = useParams<{
    dataExportId: string;
    orgId: string;
  }>();

  const {
    data: download,
    isPending,
    isError,
    error,
  } = useQuery({
    ...apiOptions.as<Download>()(
      '/organizations/$organizationIdOrSlug/data-export/$dataExportId/',
      {path: {organizationIdOrSlug: orgSlug, dataExportId}, staleTime: 0}
    ),
  });

  const navigate = useNavigate();

  if (isNotFoundError(error)) {
    return <NotFound />;
  }

  if (isError) {
    const errDetail =
      error instanceof RequestError ? error.responseJSON?.detail : undefined;
    return (
      <Layout>
        <main>
          <Header>
            <h3>
              {error instanceof RequestError
                ? `${error.status} - ${error.statusText ?? ''}`
                : error.message}
            </h3>
          </Header>
          {errDetail && (
            <Body>
              <p>{errDetail as string}</p>
            </Body>
          )}
        </main>
      </Layout>
    );
  }

  if (isPending) {
    return <LoadingIndicator />;
  }

  const getActionLink = (
    queryType: ExportQueryType,
    traceItemDataset?: TraceItemDataset
  ): string => {
    switch (queryType) {
      case ExportQueryType.ISSUES_BY_TAG:
        return `/organizations/${orgSlug}/issues/`;
      case ExportQueryType.DISCOVER:
        return `/organizations/${orgSlug}/explore/discover/queries/`;
      case ExportQueryType.EXPLORE:
      case ExportQueryType.TRACE_ITEM_FULL_EXPORT:
        if (traceItemDataset === TraceItemDataset.LOGS) {
          return `/organizations/${orgSlug}/explore/logs/`;
        }
        return `/organizations/${orgSlug}/explore/traces/`;
      default:
        return '/';
    }
  };

  const early = (
    <Fragment>
      <Header>
        <h3>
          {t('What are')}
          <i>{t(' you ')}</i>
          {t('doing here?')}
        </h3>
      </Header>
      <Body>
        <p>
          {t(
            "Not that its any of our business, but were you invited to this page? It's just that we don't exactly remember emailing you about it."
          )}
        </p>
        <p>{t("Close this window and we'll email you when your download is ready.")}</p>
      </Body>
    </Fragment>
  );

  const openInDiscover = () => {
    const {
      query: {info},
    } = download;

    navigate({
      pathname: normalizeUrl(`/organizations/${orgSlug}/explore/discover/results/`),
      search: stringifySearch({...info}),
    });
  };

  const openInExplore = () => {
    const {query} = download;

    if (
      query.type !== ExportQueryType.EXPLORE &&
      query.type !== ExportQueryType.TRACE_ITEM_FULL_EXPORT
    ) {
      return;
    }

    const {info} = query;
    const traceItemDataset = info.dataset;

    if (traceItemDataset === TraceItemDataset.LOGS) {
      const url = getLogsUrl({
        organization: orgSlug,
        selection: {
          datetime: {
            end: info.end ?? null,
            start: info.start ?? null,
            utc: null,
            period: info.statsPeriod ?? null,
          },
          environments: info.environment ?? [],
          projects: info.project,
        },
        query: info.query,
        field: info.field,
        caseInsensitive: info.caseInsensitive,
      });
      navigate(url);
      return;
    }

    // We can't pass in explore queries the same way we pass in discover queries to the url.
    // Explore queries need to have field or aggregateField depending on the mode it's in.
    // We're structuring the info object to include the correct formatting.

    const equations = Array.isArray(info.equations) ? info.equations : [];
    const aggregates = Array.isArray(info.field)
      ? info.field.filter((field: string) => isAggregateField(field))
      : [];

    const fields = Array.isArray(info.field)
      ? info.field.filter((field: string) => !isAggregateField(field))
      : [];

    const mode = aggregates.length + equations.length > 0 ? Mode.AGGREGATE : Mode.SAMPLES;

    const groupBy = fields.map(field => ({groupBy: field}));
    const aggregateFields = aggregates.map(aggregate => ({yAxes: [aggregate]}));
    const equationFields = equations.map(equation => ({yAxes: [equation]}));

    const aggregateInfo = {
      mode,
      aggregateField: [...groupBy, ...aggregateFields, ...equationFields],
      field: [],
    };

    const samplesInfo = {mode, aggregateField: [], field: fields};

    navigate({
      pathname: normalizeUrl(`/organizations/${orgSlug}/explore/traces/`),
      search: stringifySearch({
        ...info,
        ...(mode === Mode.AGGREGATE ? aggregateInfo : samplesInfo),
      }),
    });
  };

  const {query} = download;
  const actionLink =
    query.type === ExportQueryType.EXPLORE ||
    query.type === ExportQueryType.TRACE_ITEM_FULL_EXPORT
      ? getActionLink(query.type, query.info.dataset)
      : getActionLink(query.type);

  const content =
    download.status === DownloadStatus.EARLY ? (
      early
    ) : download.status === DownloadStatus.EXPIRED ? (
      <ExpiredDownload actionLink={actionLink} />
    ) : (
      <ValidDownload
        dataExportId={dataExportId}
        download={download}
        onOpenInDiscover={openInDiscover}
        onOpenInExplore={openInExplore}
        orgSlug={orgSlug}
      />
    );

  return (
    <SentryDocumentTitle title={t('Download Center')}>
      <Layout>
        <main>{content}</main>
      </Layout>
    </SentryDocumentTitle>
  );
}

const Header = styled('header')`
  border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
  padding: ${p => p.theme.space['2xl']} 40px 0;
  h3 {
    font-size: ${p => p.theme.font.size['2xl']};
    margin: 0 0 ${p => p.theme.space['2xl']} 0;
  }
`;

const Body = styled('div')`
  padding: ${p => p.theme.space.xl} 40px;
  max-width: 500px;
  p {
    margin: ${p => p.theme.space.lg} 0;
  }
`;

const DownloadButton = styled(LinkButton)`
  margin-bottom: ${p => p.theme.space.lg};
`;
