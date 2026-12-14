import styled from '@emotion/styled';
import {PlatformIcon} from 'platformicons';

import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';

type RenderingSystemProps = {platform?: string; system?: string};

function RenderingSystem({platform, system}: RenderingSystemProps) {
  const organization = useOrganization();
  return (
    <Container>
      <Tooltip title={t('Rendering System: %s', system ?? t('Unknown'))}>
        <PlatformIcon
          onMouseEnter={() => {
            trackAnalytics('issue_details.view_hierarchy.hover_rendering_system', {
              organization,
              platform,
              user_org_role: organization.orgRole,
            });
          }}
          data-test-id="rendering-system-icon"
          platform={platform ?? 'generic'}
          size={21}
          radius={null}
        />
      </Tooltip>
    </Container>
  );
}

export {RenderingSystem};

const Container = styled('div')`
  position: absolute;
  top: -0.5px;
  left: -${p => p.theme.space['2xl']};
  z-index: 1;

  img {
    border-radius: ${p => p.theme.radius.xs} 0 0 ${p => p.theme.radius.xs};
  }
`;
