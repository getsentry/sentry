import {Fragment} from 'react';
import styled from '@emotion/styled';
import {VisuallyHidden} from '@react-aria/visually-hidden';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {Flex} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import type {AvatarUser} from 'sentry/types/user';
import type {SnapshotApprover} from 'sentry/views/preprod/types/snapshotTypes';

const MAX_VISIBLE_APPROVERS = 2;

interface SnapshotApprovedTagProps {
  label: string;
  approvers?: SnapshotApprover[];
  /**
   * Shown when there are no approvers to show in its place.
   */
  icon?: React.ReactNode;
  tooltip?: React.ReactNode;
}

function approverName(approver: SnapshotApprover) {
  return approver.name || approver.username || approver.email || t('Unknown user');
}

function toAvatarUser(approver: SnapshotApprover, index: number): AvatarUser {
  return {
    // The backend dedupes approvers on a namespaced key but serialises the bare
    // id, so a Sentry user and a GitHub user can arrive sharing one. The avatars
    // are keyed on this.
    id: approver.id ? `${approver.source}:${approver.id}` : `approver-${index}`,
    name: approverName(approver),
    email: approver.email ?? '',
    username: approver.username ?? '',
    ip_address: '',
    avatar: approver.avatar_url
      ? {avatarType: 'upload' as const, avatarUuid: '', avatarUrl: approver.avatar_url}
      : undefined,
  };
}

export function SnapshotApprovedTag({
  label,
  approvers = [],
  icon,
  tooltip,
}: SnapshotApprovedTagProps) {
  const visibleApprovers = approvers.slice(0, MAX_VISIBLE_APPROVERS);
  const overflowCount = approvers.length - visibleApprovers.length;
  const approvedBy =
    approvers.length > 0
      ? `${t('Approved by')}: ${approvers.map(approverName).join(', ')}`
      : null;

  const tag = (
    <Tag
      variant="success"
      icon={
        visibleApprovers.length > 0 ? (
          // One element, so the pill's gap sits between the avatars and the
          // label rather than between the avatars, where it would cancel the
          // overlap.
          <Flex aria-hidden>
            {visibleApprovers.map(toAvatarUser).map(user => (
              <OverlappingAvatar key={user.id} user={user} size={12} />
            ))}
          </Flex>
        ) : (
          icon
        )
      }
    >
      {overflowCount > 0 && <span aria-hidden>{`+${overflowCount}`}</span>}
      <span>{label}</span>
      {approvedBy && <VisuallyHidden>{approvedBy}</VisuallyHidden>}
    </Tag>
  );

  // One tooltip for the whole tag: avatar tooltips would nest inside it.
  const title =
    approvedBy && tooltip ? (
      <Fragment>
        <div>{approvedBy}</div>
        <div>{tooltip}</div>
      </Fragment>
    ) : (
      (approvedBy ?? tooltip)
    );

  return title ? (
    <Tooltip aria-label={t('Snapshot approval')} title={title}>
      {tag}
    </Tooltip>
  ) : (
    tag
  );
}

const OverlappingAvatar = styled(UserAvatar)`
  & + & {
    margin-left: -4px;
  }
`;
