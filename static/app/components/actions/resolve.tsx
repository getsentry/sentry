import {Fragment} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {IconReleases} from '@sentry/icons/releases';

import {Button, ButtonBar, LinkButton} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import type {MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Flex} from '@sentry/scraps/layout';
import {useModal} from '@sentry/scraps/modal';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import type {GroupStatusResolution, ResolvedStatusDetails} from 'sentry/types/group';
import {GroupStatus} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {formatVersion} from 'sentry/utils/versions/formatVersion';
import {isSemverRelease} from 'sentry/utils/versions/isSemverRelease';
import {useProjectLatestSemverRelease} from 'sentry/views/issueDetails/useProjectLatestSemverRelease';

// Only fetched when one of the custom resolution menu items is picked.
const loadCustomCommitsResolutionModal = () =>
  import('sentry/components/customCommitsResolutionModal');
const loadCustomResolutionModal = () => import('sentry/components/customResolutionModal');

function SetupReleasesPrompt() {
  return (
    <SetupReleases>
      <IconReleases size="xl" />
      <div>
        <SetupReleasesHeader>
          {t('Resolving is better with Releases')}
        </SetupReleasesHeader>
        {t(
          'Set up Releases so Sentry can bother you when this problem comes back in a future release.'
        )}
      </div>
      <LinkButton
        variant="primary"
        external
        size="xs"
        href="https://docs.sentry.io/product/releases/setup/"
        analyticsEventName="Issue Actions: Resolve Release Setup Prompt Clicked"
        analyticsEventKey="issue_actions.resolve_release_setup_prompt_clicked"
      >
        {t('Set up Releases Now')}
      </LinkButton>
    </SetupReleases>
  );
}

interface ResolveDropdownMenuProps {
  confirmLabel: string;
  hasRelease: boolean;
  hasSemverReleaseFeature: boolean;
  onUpdate: (data: GroupStatusResolution) => void;
  size: 'xs' | 'sm';
  confirmMessage?: React.ReactNode;
  disableDropdown?: boolean;
  disabled?: boolean;
  latestRelease?: Project['latestRelease'];
  latestSemverRelease?: {version: string};
  multipleProjectsSelected?: boolean;
  project?: Project;
  shouldConfirm?: boolean;
  variant?: 'primary' | 'secondary';
}

function ResolveDropdownMenu({
  size,
  confirmLabel,
  confirmMessage,
  hasRelease,
  latestRelease,
  shouldConfirm,
  disabled,
  disableDropdown,
  variant,
  project,
  multipleProjectsSelected,
  hasSemverReleaseFeature,
  latestSemverRelease,
  onUpdate,
}: ResolveDropdownMenuProps) {
  const {openModal} = useModal();
  const organization = useOrganization();
  const projectSlug = project?.slug;
  const shouldDisplayCta = !hasRelease && !multipleProjectsSelected;
  const actionTitle = shouldDisplayCta
    ? t('Set up release tracking in order to use this feature.')
    : '';

  const onActionOrConfirm = (onAction: () => void) => {
    openConfirmModal({
      bypass: !shouldConfirm,
      onConfirm: onAction,
      message: confirmMessage,
      confirmText: confirmLabel,
    });
  };

  function handleCommitResolution(statusDetails: ResolvedStatusDetails) {
    onUpdate({status: GroupStatus.RESOLVED, statusDetails, substatus: null});
  }

  function handleAnotherExistingReleaseResolution(statusDetails: ResolvedStatusDetails) {
    onUpdate({status: GroupStatus.RESOLVED, statusDetails, substatus: null});
    trackAnalytics('resolve_issue', {organization, release: 'anotherExisting'});
  }

  function handleCurrentReleaseResolution({
    isLatestSemverRelease,
  }: {
    isLatestSemverRelease: boolean;
  }) {
    if (hasRelease) {
      onUpdate({
        status: GroupStatus.RESOLVED,
        statusDetails: {
          inRelease: isLatestSemverRelease
            ? latestSemverRelease?.version
            : latestRelease
              ? latestRelease.version
              : 'latest',
        },
        substatus: null,
      });
    }

    trackAnalytics('resolve_issue', {
      organization,
      release: isLatestSemverRelease ? 'current-semver' : 'current',
    });
  }

  function handleNextReleaseResolution() {
    if (hasRelease) {
      onUpdate({
        status: GroupStatus.RESOLVED,
        statusDetails: {inNextRelease: true},
        substatus: null,
      });
    }

    trackAnalytics('resolve_issue', {organization, release: 'next'});
  }

  async function openCustomCommitModal() {
    const {CustomCommitsResolutionModal} = await loadCustomCommitsResolutionModal();
    openModal(deps => (
      <CustomCommitsResolutionModal
        {...deps}
        onSelected={(statusDetails: ResolvedStatusDetails) =>
          handleCommitResolution(statusDetails)
        }
        orgSlug={organization.slug}
        projectSlug={projectSlug!}
      />
    ));
  }

  async function openCustomReleaseModal() {
    const {CustomResolutionModal} = await loadCustomResolutionModal();
    openModal(deps => (
      <CustomResolutionModal
        {...deps}
        onSelected={(statusDetails: ResolvedStatusDetails) =>
          handleAnotherExistingReleaseResolution(statusDetails)
        }
        project={project}
      />
    ));
  }

  const isSemver = latestRelease ? isSemverRelease(latestRelease.version) : false;
  const items: MenuItemProps[] = [
    {
      key: 'next-release',
      label: t('The next release'),
      details: actionTitle ? actionTitle : t('The next release after the current one'),
      onAction: () => onActionOrConfirm(handleNextReleaseResolution),
    },
    ...(hasSemverReleaseFeature && latestSemverRelease?.version
      ? [
          {
            key: 'semver-release',
            label: t('The current semver release'),
            details: (
              <Flex align="center" gap="2xs">
                {actionTitle ? (
                  actionTitle
                ) : (
                  <Fragment>
                    <div>
                      <MaxReleaseWidthWrapper>
                        {formatVersion(latestSemverRelease.version)}
                      </MaxReleaseWidthWrapper>
                    </div>{' '}
                  </Fragment>
                )}
              </Flex>
            ),
            onAction: () =>
              onActionOrConfirm(() =>
                handleCurrentReleaseResolution({isLatestSemverRelease: true})
              ),
          },
        ]
      : [
          {
            key: 'current-release',
            label: t('The current release'),
            details: (
              <Flex align="center" gap="2xs">
                {actionTitle ? (
                  actionTitle
                ) : latestRelease ? (
                  <Fragment>
                    <div>
                      <MaxReleaseWidthWrapper>
                        {formatVersion(latestRelease.version)}
                      </MaxReleaseWidthWrapper>
                    </div>{' '}
                    ({isSemver ? t('semver') : t('non-semver')})
                  </Fragment>
                ) : null}
              </Flex>
            ),
            onAction: () =>
              onActionOrConfirm(() =>
                handleCurrentReleaseResolution({isLatestSemverRelease: false})
              ),
          },
        ]),
    {
      key: 'another-release',
      label: t('Another existing release\u2026'),
      onAction: openCustomReleaseModal,
    },
    {key: 'a-commit', label: t('A commit\u2026'), onAction: openCustomCommitModal},
  ];

  const isDisabled = projectSlug ? disableDropdown : disabled;

  return (
    <StyledDropdownMenu
      itemsHidden={shouldDisplayCta}
      items={items}
      trigger={(triggerProps, isOpen) => (
        <OverlayTrigger.IconButton
          {...triggerProps}
          size={size}
          variant={variant}
          aria-label={t('More resolve options')}
          icon={<IconChevron direction={isOpen ? 'up' : 'down'} size="xs" />}
          disabled={isDisabled}
        />
      )}
      disabledKeys={
        multipleProjectsSelected
          ? ['next-release', 'current-release', 'another-release', 'a-commit']
          : disabled || !hasRelease
            ? [
                'next-release',

                ...(hasSemverReleaseFeature && latestSemverRelease?.version
                  ? ['semver-release']
                  : ['current-release']),
                'another-release',
              ]
            : []
      }
      menuTitle={shouldDisplayCta ? <SetupReleasesPrompt /> : t('Resolved In')}
      isDisabled={isDisabled}
    />
  );
}

interface ResolveActionsProps {
  hasRelease: boolean;
  hasSemverReleaseFeature: boolean;
  onUpdate: (data: GroupStatusResolution) => void;
  project: Project | undefined;
  confirmLabel?: string;
  confirmMessage?: React.ReactNode;
  disableDropdown?: boolean;
  disableResolveInRelease?: boolean;
  disabled?: boolean;
  latestRelease?: Project['latestRelease'];
  multipleProjectsSelected?: boolean;
  projectFetchError?: boolean;
  shouldConfirm?: boolean;
  size?: 'xs' | 'sm';
  variant?: 'primary' | 'secondary';
}

export function ResolveActions({
  size = 'xs',
  confirmLabel = t('Resolve'),
  project,
  hasRelease,
  latestRelease,
  confirmMessage,
  shouldConfirm,
  disabled,
  disableDropdown,
  disableResolveInRelease,
  variant = 'secondary',
  projectFetchError,
  multipleProjectsSelected,
  hasSemverReleaseFeature,
  onUpdate,
}: ResolveActionsProps) {
  // resolve in semver release is eligible if the flag is enabled,
  // only 1 project is selected,
  // and resolve in release is not disabled
  const latestSemverRelease = useProjectLatestSemverRelease({
    enabled:
      Boolean(hasSemverReleaseFeature) &&
      !multipleProjectsSelected &&
      !disableResolveInRelease,
  });

  return (
    <Tooltip disabled={!projectFetchError} title={t('Error fetching project')}>
      <ButtonBar>
        <Button
          variant={variant}
          size={size}
          tooltipProps={{
            delay: 1000,
            disabled,
            title: t("We'll nag you with a notification if another event is seen."),
          }}
          onClick={() =>
            openConfirmModal({
              bypass: !shouldConfirm,
              onConfirm: () =>
                onUpdate({
                  status: GroupStatus.RESOLVED,
                  statusDetails: {},
                  substatus: null,
                }),
              message: confirmMessage,
              confirmText: confirmLabel,
            })
          }
          disabled={disabled}
        >
          {t('Resolve')}
        </Button>
        {!disableResolveInRelease && (
          <ResolveDropdownMenu
            size={size}
            confirmLabel={confirmLabel}
            confirmMessage={confirmMessage}
            project={project}
            hasRelease={hasRelease}
            latestRelease={latestRelease}
            shouldConfirm={shouldConfirm}
            disabled={disabled}
            disableDropdown={disableDropdown}
            variant={variant}
            multipleProjectsSelected={multipleProjectsSelected}
            hasSemverReleaseFeature={hasSemverReleaseFeature}
            latestSemverRelease={latestSemverRelease}
            onUpdate={onUpdate}
          />
        )}
      </ButtonBar>
    </Tooltip>
  );
}

/**
 * Used to hide the list items when prompting to set up releases
 */
const StyledDropdownMenu = styled(DropdownMenu)<{itemsHidden: boolean}>`
  ${p =>
    p.itemsHidden &&
    css`
      ul {
        display: none;
      }
    `}
`;

const SetupReleases = styled('div')`
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space.xl};
  align-items: center;
  padding: ${p => p.theme.space.xl} 0;
  text-align: center;
  color: ${p => p.theme.colors.gray500};
  width: 250px;
  white-space: normal;
  font-weight: ${p => p.theme.font.weight.sans.regular};
`;

const SetupReleasesHeader = styled('h6')`
  font-size: ${p => p.theme.font.size.md};
  margin-bottom: ${p => p.theme.space.md};
`;

const MaxReleaseWidthWrapper = styled('div')`
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 250px;
`;
