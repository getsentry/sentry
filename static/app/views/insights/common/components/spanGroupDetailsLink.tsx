import {Container} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';

import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useLocation} from 'sentry/utils/useLocation';
import {useModuleURL} from 'sentry/views/insights/common/utils/useModuleURL';
import {type ModuleName} from 'sentry/views/insights/types';

import {OverflowEllipsisTextContainer} from './textAlign';

interface Props {
  description: React.ReactNode;
  // extra query params to add to the link
  moduleName: ModuleName.DB | ModuleName.RESOURCE;
  projectId: number;
  group?: string | null;
}

export function SpanGroupDetailsLink({moduleName, group, projectId, description}: Props) {
  const location = useLocation();

  const moduleURL = useModuleURL(moduleName);

  const queryString = {...location.query, project: projectId};

  return (
    <OverflowEllipsisTextContainer>
      {group ? (
        <Container display="inline-block" minWidth="24px">
          {props => (
            <Link
              {...props}
              to={normalizeUrl(
                `${moduleURL}/spans/span/${group}/?${qs.stringify(queryString)}`
              )}
            >
              {description}
            </Link>
          )}
        </Container>
      ) : (
        description
      )}
    </OverflowEllipsisTextContainer>
  );
}
