import {Tooltip} from '@sentry/scraps/tooltip';

import {PlatformList} from 'sentry/components/platformList';
import type {AvatarProject} from 'sentry/types/project';
import {getPlatformName} from 'sentry/utils/getPlatformName';

import type {AvatarProps} from './avatar';

interface ProjectAvatarProps extends AvatarProps {
  project: AvatarProject;
  ref?: React.Ref<HTMLDivElement>;
  tooltip?: string;
}

export function ProjectAvatar({
  ref,
  project,
  hasTooltip,
  tooltip,
  ...props
}: ProjectAvatarProps) {
  // Many platform icons are hard to recognize, so name the platform on hover
  // unless the caller opts out or supplies its own tooltip.
  const platformName = getPlatformName(project?.platform ?? null);
  const title = hasTooltip ? (tooltip ?? platformName) : platformName;

  return (
    <Tooltip disabled={hasTooltip === false || !title} title={title}>
      <PlatformList
        // `platform` is a user selectable option that is performed during the onboarding process. The reason why this
        // is not the default is because there currently is no way to update it. Fallback to this if project does not
        // have recent events with a platform.
        platforms={project?.platform ? [project.platform] : []}
        {...props}
        ref={ref}
        max={1}
      />
    </Tooltip>
  );
}
