import {ActorAvatar} from '@sentry/scraps/avatar';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {ShortId} from 'sentry/components/group/inboxBadges/shortId';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {t} from 'sentry/locale';
import type {Actor} from 'sentry/types/core';
import type {AvatarProject} from 'sentry/types/project';

interface DetectorIssuePreviewProps {
  issueTitle: string;
  subtitle: string;
  assignee?: Actor;
  project?: AvatarProject;
}

export function DetectorIssuePreview({
  issueTitle,
  project,
  subtitle,
  assignee,
}: DetectorIssuePreviewProps) {
  const projectSlug = project?.slug ?? 'project';
  const shortId = `${projectSlug.toUpperCase()}-D3M0`;

  return (
    <Table
      style={{gridTemplateColumns: '1fr auto auto auto auto auto'}}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Issue')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Last Seen')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Age')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Events')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Users')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Assignee')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      <Table.Row>
        <Table.RowCell>
          <Stack gap="xs">
            <Text bold size="lg">
              {issueTitle}
            </Text>
            <Text size="md">{subtitle}</Text>
            <Flex align="center" gap="xs">
              {project && <ProjectBadge project={project} avatarSize={14} hideName />}
              <Text size="sm" variant="muted">
                <ShortId shortId={shortId} />
              </Text>
            </Flex>
          </Stack>
        </Table.RowCell>
        <Table.RowCell justify="end">2min ago</Table.RowCell>
        <Table.RowCell justify="end">4h</Table.RowCell>
        <Table.RowCell justify="end">1.2k</Table.RowCell>
        <Table.RowCell justify="end">620</Table.RowCell>
        <Table.RowCell justify="center">
          {assignee && <ActorAvatar actor={assignee} size={20} />}
        </Table.RowCell>
      </Table.Row>
    </Table>
  );
}
