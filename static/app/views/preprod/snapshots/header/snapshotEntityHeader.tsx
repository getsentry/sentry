import {IconBranch} from '@sentry/icons/branch';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconCommit} from '@sentry/icons/commit';
import {IconPullRequest} from '@sentry/icons/pullRequest';
import {IconTimer} from '@sentry/icons/timer';

import {Tag} from '@sentry/scraps/badge';
import {EntityHeader} from '@sentry/scraps/entityHeader';
import type {
  EntityHeaderMetadataItemProps,
  EntityHeaderProps,
  EntityHeaderTitleProps,
} from '@sentry/scraps/entityHeader';

import {t} from 'sentry/locale';
import {SnapshotApprovedTag} from 'sentry/views/preprod/components/snapshotApprovedTag';
import {SnapshotStatusBadge} from 'sentry/views/preprod/components/snapshotStatusBadge';
import type {SnapshotDetailsApiResponse} from 'sentry/views/preprod/types/snapshotTypes';
import {getBranchUrl, getPrUrl, getShaUrl} from 'sentry/views/preprod/utils/vcsLinkUtils';

const AUTO_APPROVED_EXPLANATION = t(
  'Automatically approved because the changes match a previously approved build on this PR.'
);

interface SnapshotEntityHeaderProps {
  data: SnapshotDetailsApiResponse | undefined;
  isLoading?: boolean;
}

function approvalTag(data: SnapshotDetailsApiResponse) {
  const {approval_status: approvalStatus, comparison_state: comparisonState} = data;

  if (comparisonState !== 'success') {
    return (
      <SnapshotStatusBadge
        comparisonState={comparisonState}
        approvalStatus={approvalStatus}
        errorMessage={data.comparison_error_message}
        approvers={data.approvers}
      />
    );
  }

  if (approvalStatus === 'auto_approved') {
    return (
      <SnapshotApprovedTag
        label={t('Auto-approved')}
        icon={<IconCheckmark />}
        tooltip={AUTO_APPROVED_EXPLANATION}
      />
    );
  }

  if (approvalStatus === 'approved') {
    return (
      <SnapshotApprovedTag
        label={t('Approved')}
        icon={<IconCheckmark />}
        approvers={data.approvers}
      />
    );
  }

  if (approvalStatus === 'requires_approval') {
    return (
      <Tag variant="warning" icon={<IconTimer />}>
        {t('Needs approval')}
      </Tag>
    );
  }

  return null;
}

function buildTitle(data: SnapshotDetailsApiResponse): EntityHeaderTitleProps {
  return {
    type: 'text',
    label: t('App'),
    // Required by the snapshot upload endpoint, but nullable everywhere it is
    // typed. The fallback matches the one the GitHub check renders.
    value: data.app_id || t('Unknown App'),
    tags: [approvalTag(data)],
  };
}

function vcsItem(
  item: {
    label: string;
    leadingGraphic: EntityHeaderMetadataItemProps['leadingGraphic'];
    value: string;
  },
  url: string | null
): EntityHeaderMetadataItemProps {
  return url ? {...item, type: 'link', externalHref: url} : {...item, type: 'text'};
}

function buildMetadata(data: SnapshotDetailsApiResponse): EntityHeaderProps['metadata'] {
  const {vcs_info: vcsInfo} = data;
  const shortSha = vcsInfo.head_sha?.slice(0, 7);

  return {
    label: t('Snapshot build'),
    items: [
      vcsInfo.pr_number
        ? vcsItem(
            {
              label: t('Pull request'),
              value: `#${vcsInfo.pr_number}`,
              leadingGraphic: <IconPullRequest size="md" />,
            },
            getPrUrl(vcsInfo)
          )
        : null,
      vcsInfo.head_ref
        ? vcsItem(
            {
              label: t('Branch'),
              value: vcsInfo.head_ref,
              leadingGraphic: <IconBranch size="md" />,
            },
            getBranchUrl(vcsInfo, vcsInfo.head_ref)
          )
        : null,
      shortSha
        ? vcsItem(
            {
              label: t('Commit'),
              value: shortSha,
              leadingGraphic: <IconCommit size="md" />,
            },
            getShaUrl(vcsInfo, vcsInfo.head_sha)
          )
        : null,
    ],
  };
}

export function SnapshotEntityHeader({data, isLoading}: SnapshotEntityHeaderProps) {
  if (!data) {
    return (
      <EntityHeader
        isLoading
        title={{type: 'text', label: t('App'), value: t('Unknown App')}}
        metadata={{label: t('Snapshot build'), items: [null, null, null]}}
      />
    );
  }

  return (
    <EntityHeader
      isLoading={isLoading}
      title={buildTitle(data)}
      metadata={buildMetadata(data)}
    />
  );
}
