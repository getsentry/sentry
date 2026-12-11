import {Fragment} from 'react';
import {css, type Theme} from '@emotion/react';
import {useQuery} from '@tanstack/react-query';
import partition from 'lodash/partition';

import {LinkButton} from '@sentry/scraps/button';
import {Container, Grid} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {getFileName} from 'sentry/components/events/interfaces/debugMeta/utils';
import {LoadingError} from 'sentry/components/loadingError';
import {t} from 'sentry/locale';
import type {DebugFile} from 'sentry/types/debugFiles';
import {DebugFileFeature} from 'sentry/types/debugFiles';
import type {ImageCandidate, ImageWithCombinedStatus} from 'sentry/types/debugImage';
import {CandidateDownloadStatus} from 'sentry/types/debugImage';
import type {Event} from 'sentry/types/event';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {displayReprocessEventAction} from 'sentry/utils/displayReprocessEventAction';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getPrettyFileType} from 'sentry/views/settings/projectDebugFiles/utils';

import {Candidates} from './candidates';
import {GeneralInfo} from './generalInfo';
import {ReprocessAlert} from './reprocessAlert';
import {INTERNAL_SOURCE, INTERNAL_SOURCE_LOCATION} from './utils';

type ImageCandidates = ImageCandidate[];

type DebugImageDetailsProps = ModalRenderProps & {
  event: Event;
  organization: Organization;
  projSlug: Project['slug'];
  image?: ImageWithCombinedStatus;
  onReprocessEvent?: () => void;
};

function compareOptionalStrings(a: string | undefined, b: string | undefined) {
  if (a === b) {
    return 0;
  }
  if (a === undefined) {
    return 1;
  }
  if (b === undefined) {
    return -1;
  }
  return a < b ? -1 : 1;
}

function compareCandidates(a: ImageCandidate, b: ImageCandidate) {
  return (
    compareOptionalStrings(a.source_name, b.source_name) ||
    compareOptionalStrings(a.location, b.location)
  );
}

function sortCandidates(
  candidates: ImageCandidates,
  unAppliedCandidates: ImageCandidates
): ImageCandidates {
  const [noPermissionCandidates, restNoPermissionCandidates] = partition(
    candidates,
    candidate => candidate.download.status === CandidateDownloadStatus.NO_PERMISSION
  );

  const [malFormedCandidates, restMalFormedCandidates] = partition(
    restNoPermissionCandidates,
    candidate => candidate.download.status === CandidateDownloadStatus.MALFORMED
  );

  const [errorCandidates, restErrorCandidates] = partition(
    restMalFormedCandidates,
    candidate => candidate.download.status === CandidateDownloadStatus.ERROR
  );

  const [okCandidates, restOKCandidates] = partition(
    restErrorCandidates,
    candidate => candidate.download.status === CandidateDownloadStatus.OK
  );

  const [deletedCandidates, notFoundCandidates] = partition(
    restOKCandidates,
    candidate => candidate.download.status === CandidateDownloadStatus.DELETED
  );

  return [
    ...noPermissionCandidates.toSorted(compareCandidates),
    ...malFormedCandidates.toSorted(compareCandidates),
    ...errorCandidates.toSorted(compareCandidates),
    ...okCandidates.toSorted(compareCandidates),
    ...deletedCandidates.toSorted(compareCandidates),
    ...unAppliedCandidates.toSorted(compareCandidates),
    ...notFoundCandidates.toSorted(compareCandidates),
  ];
}

function getCandidates({
  debugFiles,
  image,
  isLoading,
}: {
  debugFiles: DebugFile[] | undefined;
  image: DebugImageDetailsProps['image'];
  isLoading: boolean;
}) {
  const {candidates = []} = image ?? {};

  if (!debugFiles || isLoading) {
    return candidates;
  }

  const debugFileCandidates = candidates.map(({location, ...candidate}) => ({
    ...candidate,
    location: location?.includes(INTERNAL_SOURCE_LOCATION)
      ? location.split(INTERNAL_SOURCE_LOCATION)[1]
      : location,
  }));

  const candidateLocations = new Set(
    debugFileCandidates.map(({location}) => location).filter(location => !!location)
  );

  const [unAppliedDebugFiles, appliedDebugFiles] = partition(
    debugFiles,
    debugFile => !candidateLocations.has(debugFile.id)
  );

  const unAppliedCandidates = unAppliedDebugFiles.map(debugFile => {
    const {
      data,
      symbolType,
      objectName: filename,
      id: location,
      size,
      dateCreated,
      cpuName,
    } = debugFile;

    const features = data?.features ?? [];

    return {
      download: {
        status: CandidateDownloadStatus.UNAPPLIED,
        features: {
          has_sources: features.includes(DebugFileFeature.SOURCES),
          has_debug_info: features.includes(DebugFileFeature.DEBUG),
          has_unwind_info: features.includes(DebugFileFeature.UNWIND),
          has_symbols: features.includes(DebugFileFeature.SYMTAB),
        },
      },
      cpuName,
      location,
      filename,
      size,
      dateCreated,
      symbolType,
      fileType: getPrettyFileType(debugFile),
      source: INTERNAL_SOURCE,
      source_name: t('Sentry'),
    };
  });

  const [debugFileInternalOkCandidates, debugFileOtherCandidates] = partition(
    debugFileCandidates,
    debugFileCandidate =>
      debugFileCandidate.download.status === CandidateDownloadStatus.OK &&
      debugFileCandidate.source === INTERNAL_SOURCE
  );

  const convertedDebugFileInternalOkCandidates = debugFileInternalOkCandidates.map(
    debugFileOkCandidate => {
      const internalDebugFileInfo = appliedDebugFiles.find(
        appliedDebugFile => appliedDebugFile.id === debugFileOkCandidate.location
      );

      if (!internalDebugFileInfo) {
        return {
          ...debugFileOkCandidate,
          download: {
            ...debugFileOkCandidate.download,
            status: CandidateDownloadStatus.DELETED,
          },
        };
      }

      const {
        symbolType,
        objectName: filename,
        id: location,
        size,
        dateCreated,
      } = internalDebugFileInfo;

      return {
        ...debugFileOkCandidate,
        location,
        filename,
        size,
        dateCreated,
        symbolType,
        prettyFileType: getPrettyFileType(internalDebugFileInfo),
      };
    }
  );

  return sortCandidates(
    [
      ...convertedDebugFileInternalOkCandidates,
      ...debugFileOtherCandidates,
    ] as ImageCandidates,
    unAppliedCandidates as ImageCandidates
  );
}

export function DebugImageDetails({
  image,
  projSlug,
  Header,
  Body,
  Footer,
  event,
  onReprocessEvent,
}: DebugImageDetailsProps) {
  const organization = useOrganization();
  const api = useApi();
  const hasUploadedDebugFiles =
    image?.candidates?.some(candidate => candidate.source === INTERNAL_SOURCE) ?? false;

  const {
    data: debugFiles,
    isPending,
    isError,
    refetch,
  } = useQuery({
    ...apiOptions.as<DebugFile[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/files/dsyms/',
      {
        path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: projSlug},
        query: {
          debug_id: image?.debug_id,
          code_id: image?.code_id,
          // FIXME(swatinem): Ideally we should not filter here at all,
          // though Symbolicator does not currently report `bcsymbolmap` and `il2cpp`
          // candidates, and we would thus show bogus "unapplied" entries for those,
          // which would probably confuse people more than not seeing successfully
          // fetched candidates for those two types of files.
          file_formats: [
            'breakpad',
            'macho',
            'elf',
            'pe',
            'pdb',
            'sourcebundle',
            'wasm',
            'portablepdb',
          ],
        },
        staleTime: 0,
      }
    ),
    enabled: hasUploadedDebugFiles,
  });

  const {code_file, status} = image ?? {};
  const candidates = getCandidates({debugFiles, image, isLoading: isPending});
  const fileName = getFileName(code_file);
  const haveCandidatesUnappliedDebugFile = candidates.some(
    candidate => candidate.download.status === CandidateDownloadStatus.UNAPPLIED
  );
  const hasReprocessWarning =
    haveCandidatesUnappliedDebugFile &&
    displayReprocessEventAction(event) &&
    !!onReprocessEvent;

  if (isError) {
    return <LoadingError />;
  }

  const shouldShowLoadingIndicator = isPending && hasUploadedDebugFiles;

  const handleDelete = async (debugId: string) => {
    try {
      await api.requestPromise(
        getApiUrl('/projects/$organizationIdOrSlug/$projectIdOrSlug/files/dsyms/', {
          path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: projSlug},
        }),
        {method: 'DELETE', query: {id: debugId}}
      );
      refetch();
    } catch {
      toast.error(t('An error occurred while deleting the debug file.'));
    }
  };

  const debugFilesSettingsLink =
    projSlug && image?.debug_id
      ? `/settings/${organization.slug}/projects/${projSlug}/debug-symbols/?query=${image?.debug_id}`
      : undefined;

  return (
    <Fragment>
      <Header closeButton>
        <Container width="calc(100% - 40px)">
          <Heading as="h2" size="xl" variant="inherit" wordBreak="break-all">
            <Grid as="span" align="center" columns="max-content 1fr" gap="md">
              {t('Image')}
              <Text monospace size="xl">
                {fileName ?? t('Unknown')}
              </Text>
            </Grid>
          </Heading>
        </Container>
      </Header>
      <Body>
        <Text size="md">
          {textProps => (
            <Grid {...textProps} gap="2xl">
              <GeneralInfo image={image} />
              {hasReprocessWarning && (
                <ReprocessAlert
                  api={api}
                  orgSlug={organization.slug}
                  projSlug={projSlug}
                  eventId={event.id}
                  onReprocessEvent={onReprocessEvent}
                />
              )}
              <Candidates
                imageStatus={status}
                candidates={candidates}
                organization={organization}
                projSlug={projSlug}
                isLoading={shouldShowLoadingIndicator}
                eventDateReceived={event.dateReceived}
                onDelete={handleDelete}
                hasReprocessWarning={hasReprocessWarning}
              />
            </Grid>
          )}
        </Text>
      </Body>
      <Footer>
        <Grid align="center" flow="column" gap="md" whiteSpace="nowrap">
          <LinkButton
            href="https://docs.sentry.io/platforms/native/data-management/debug-files/"
            external
          >
            {t('Read the docs')}
          </LinkButton>
          {debugFilesSettingsLink && (
            <LinkButton
              tooltipProps={{
                title: t(
                  'Search for this debug file in all images for the %s project',
                  projSlug
                ),
              }}
              to={debugFilesSettingsLink}
            >
              {t('Open in Settings')}
            </LinkButton>
          )}
        </Grid>
      </Footer>
    </Fragment>
  );
}

export const modalCss = (theme: Theme) => css`
  [role='document'] {
    overflow: initial;
  }

  @media (min-width: ${theme.breakpoints.sm}) {
    width: 90%;
  }

  @media (min-width: ${theme.breakpoints.xl}) {
    width: 70%;
  }

  @media (min-width: ${theme.breakpoints['2xl']}) {
    width: 50%;
  }
`;
