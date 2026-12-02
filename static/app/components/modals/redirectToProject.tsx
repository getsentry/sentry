import {Fragment, useEffect, useState} from 'react';
import {createPath, generatePath, useLocation} from 'react-router';
import trimEnd from 'lodash/trimEnd';

import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {useMatchedRoute} from 'sentry/router/useMatchedRoute';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

interface Props extends ModalRenderProps {
  slug: string;
}

function RedirectToProjectModal({slug, Header, Body}: Props) {
  const {pattern, params} = useMatchedRoute();
  const {search, hash} = useLocation();

  const [timer, setTimer] = useState(5);

  const newPath = createPath({
    pathname: `${trimEnd(generatePath(pattern, {...params, projectId: slug}), '/')}/`,
    search,
    hash,
  });

  useEffect(() => {
    const interval = window.setInterval(() => setTimer(value => value - 1), 1000);

    return () => window.clearInterval(interval);
  }, []);

  useEffect(() => {
    if (timer <= 0) {
      testableWindowLocation.assign(newPath);
    }
  }, [timer, newPath]);

  return (
    <Fragment>
      <Header>{t('Redirecting to New Project...')}</Header>

      <Body>
        <Stack gap="lg">
          <Stack gap="sm">
            <Text>{t('The project slug has been changed.')}</Text>
            <Text variant="muted">
              {tct(
                'You will be redirected to the new project [project] in [timer] seconds...',
                {project: <strong>{slug}</strong>, timer}
              )}
            </Text>
          </Stack>
          <Flex justify="end">
            <LinkButton variant="primary" href={newPath}>
              {t('Continue to %s', slug)}
            </LinkButton>
          </Flex>
        </Stack>
      </Body>
    </Fragment>
  );
}

export {RedirectToProjectModal};
