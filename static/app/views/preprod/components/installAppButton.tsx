import type {MouseEvent} from 'react';
import {useTheme} from '@emotion/react';
import {IconDownload} from '@sentry/icons/download';

import {Button} from '@sentry/scraps/button';

import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';

import {openInstallModal} from './installModal';

interface InstallAppButtonProps {
  artifactId: string;
  projectId: string;
  source: 'build_details_sidebar' | 'builds_table';
  platform?: string | null;
  variant?: 'text' | 'icon';
}

export function InstallAppButton({
  artifactId,
  projectId,
  platform,
  source,
  variant = 'text',
}: InstallAppButtonProps) {
  const theme = useTheme();
  const organization = useOrganization();
  const handleClick = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.blur();
    trackAnalytics('preprod.builds.install_modal.opened', {
      organization,
      build_id: artifactId,
      platform,
      project_slug: projectId,
      source,
    });
    openInstallModal(artifactId, projectId);
  };

  if (variant === 'icon') {
    return (
      <Button
        aria-label={t('Install')}
        icon={<IconDownload size="sm" />}
        onClick={handleClick}
        variant="transparent"
        size="zero"
        tooltipProps={{title: t('Install')}}
      />
    );
  }

  return (
    <Button
      onClick={handleClick}
      variant="link"
      size="sm"
      style={{fontWeight: theme.font.weight.sans.regular}}
    >
      {t('Install')}
    </Button>
  );
}
