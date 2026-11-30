import {Fragment, useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Container} from '@sentry/scraps/layout';
import {Pagination} from '@sentry/scraps/pagination';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps, useGetPaginationCaption} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {detectorListApiOptions} from 'sentry/views/detectors/hooks';

const LIMIT = 5;

interface Props {
  automationId: string;
}

function ConnectedProjectRow({projectId}: {projectId: string | null}) {
  const organization = useOrganization();
  const project = useProjectFromId({project_id: projectId ?? undefined});

  if (projectId === null) {
    return (
      <Table.Row>
        <Table.RowCell>
          <Text>{t('All Projects')}</Text>
        </Table.RowCell>
      </Table.Row>
    );
  }

  if (!project) {
    return null;
  }
  return (
    <Table.Row>
      <Table.RowCell>
        <ProjectBadge
          project={project}
          to={`/organizations/${organization.slug}/issues/?project=${project.id}`}
        />
      </Table.RowCell>
    </Table.Row>
  );
}

export function ConnectedProjectsList({automationId}: Props) {
  const getPaginationCaption = useGetPaginationCaption();
  const organization = useOrganization();
  const [cursor, setCursor] = useState<string | undefined>(undefined);

  const {data, isPending, isError, isSuccess} = useQuery({
    ...detectorListApiOptions(organization, {
      query: `type:issue_stream workflow:${automationId}`,
      projects: [-1],
      includeIssueStreamDetectors: true,
      limit: LIMIT,
      cursor,
    }),
    select: selectJsonWithHeaders,
  });

  const detectors = data?.json ?? [];
  const pageLinks = data?.headers.Link;
  const totalCountInt = data?.headers['X-Hits'] ?? 0;

  const paginationCaption = isPending
    ? undefined
    : getPaginationCaption({
        cursor,
        limit: LIMIT,
        pageLength: detectors.length,
        total: totalCountInt,
      });

  return (
    <Container>
      <Table
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Name')}</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        {isPending && (
          <Fragment>
            {Array.from({length: LIMIT}).map((_, i) => (
              <Table.Row key={i}>
                <Table.RowCell>
                  <Placeholder height="20px" width="200px" />
                </Table.RowCell>
              </Table.Row>
            ))}
          </Fragment>
        )}
        {isError && <Table.Error />}
        {isSuccess && detectors.length === 0 && (
          <Table.Empty>{t('No projects connected')}</Table.Empty>
        )}
        {isSuccess &&
          detectors.map(detector => {
            return (
              <ConnectedProjectRow key={detector.id} projectId={detector.projectId} />
            );
          })}
      </Table>
      <Pagination
        onCursor={setCursor}
        {...getPaginationProps(pageLinks)}
        caption={paginationCaption}
      />
    </Container>
  );
}
