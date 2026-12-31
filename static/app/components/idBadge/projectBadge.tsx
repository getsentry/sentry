import {cloneElement, memo} from 'react';
import styled from '@emotion/styled';

import type {ProjectAvatar} from '@sentry/scraps/avatar';
import type {LinkProps} from '@sentry/scraps/link';
import {Link} from '@sentry/scraps/link';

import {t} from 'sentry/locale';
import type {AvatarProject} from 'sentry/types/project';
import {getPlatformName} from 'sentry/utils/getPlatformName';
import {makeProjectsPathname} from 'sentry/utils/url/projectPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';

import {BadgeDisplayName} from './badgeDisplayName';
import {BaseBadge, type BaseBadgeProps} from './baseBadge';

export interface ProjectBadgeProps extends BaseBadgeProps {
  project: AvatarProject;
  /**
   * Accessibility label for overriden badge link (Must set `to` prop)
   */
  ariaLabel?: LinkProps['aria-label'];
  avatarProps?: Omit<React.ComponentProps<typeof ProjectAvatar>, 'project'>;
  /**
   * If true, this component will not be a link to project details page
   */
  disableLink?: boolean;
  displayPlatformName?: boolean;
  /**
   * Hide project name and only display badge.
   */
  hideName?: boolean;
  /**
   * If true, will use default max-width, or specify one as a string
   */
  hideOverflow?: boolean | string;
  /**
   * Overrides the onClick handler for the project badge
   */
  onClick?: React.HTMLAttributes<HTMLDivElement>['onClick'];
  /**
   * Overrides where the project badge links
   */
  to?: LinkProps['to'];
}

function ProjectBadge({
  project,
  to,
  onClick,
  hideOverflow = true,
  hideName = false,
  disableLink = false,
  displayPlatformName = false,
  className,
  ariaLabel,
  ...props
}: ProjectBadgeProps) {
  const organization = useOrganization({allowNull: true});

  const badge = (
    <BaseBadge
      hideName={hideName}
      onClick={onClick}
      displayName={
        <BadgeDisplayName hideOverflow={hideOverflow}>
          {displayPlatformName && project.platform
            ? getPlatformName(project.platform)
            : project.slug}
        </BadgeDisplayName>
      }
      project={project}
      {...props}
    />
  );

  if (!disableLink && organization?.slug) {
    const defaultTo =
      makeProjectsPathname({path: `/${project.slug}/`, organization}) +
      (project.id ? `?project=${project.id}` : '');

    return (
      <StyledLink
        to={to ?? defaultTo}
        className={className}
        aria-label={to ? ariaLabel : t('View Project Details')}
        aria-description={project.slug}
      >
        {badge}
      </StyledLink>
    );
  }

  return cloneElement(badge, {className});
}

const StyledLink = styled(Link)`
  flex-shrink: 0;

  img:hover {
    cursor: pointer;
  }
`;

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing wrapped default export.
export default memo(ProjectBadge);
