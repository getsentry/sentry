import styled from '@emotion/styled';

import {Alert} from '@sentry/scraps/alert';
import {ExternalLink, Link} from '@sentry/scraps/link';

import {t, tct} from 'sentry/locale';

export function NotFound() {
  return (
    <Alert.Container>
      <Alert variant="danger">
        <Heading>{t('Page Not Found')}</Heading>
        <p>{t('The page you are looking for was not found.')}</p>
        <p>{t('You may wish to try the following:')}</p>
        <ul>
          <li>
            {t(
              `If you entered the address manually, double check the path. Did you
           forget a trailing slash?`
            )}
          </li>
          <li>
            {t(
              `If you followed a link here, try hitting back and reloading the
           page. It's possible the resource was moved out from under you.`
            )}
          </li>
          <li>
            {tct('If all else fails, [link:contact us] with more details', {
              link: (
                <ExternalLink href="https://github.com/getsentry/sentry/issues/new/choose" />
              ),
            })}
          </li>
        </ul>
        <p>
          {tct('Not sure what to do? [link:Return to the dashboard]', {
            link: <Link to="/" />,
          })}
        </p>
      </Alert>
    </Alert.Container>
  );
}

const Heading = styled('h1')`
  font-size: ${p => p.theme.font.size.lg};
  line-height: ${p => p.theme.font.lineHeight.comfortable};
  margin-bottom: ${p => p.theme.space.md};
`;
