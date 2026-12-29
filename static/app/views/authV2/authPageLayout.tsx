import {Fragment, useLayoutEffect, useState, type ReactNode} from 'react';
import {useLocation, useOutlet} from 'react-router';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconSentry} from '@sentry/icons/sentry';
import {AnimatePresence, motion} from 'motion/react';

import {Container, Flex, Stack} from '@sentry/scraps/layout';

import {InitialLoadingIndicator} from 'sentry/components/initialLoadingIndicator';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';

import {AuthLayoutContext} from './useAuthLayout';
import {AuthPageLoadingProvider} from './useAuthPageLoading';

interface AuthPageLayoutProps {
  children: (slots: {
    content: ReactNode;
    header: ReactNode;
    isLoading: boolean;
  }) => ReactNode;
  isArtworkLoading?: boolean;
}

/** Keeps the route mounted during preparation so it can report when it is ready. */
export function AuthPageLayout({
  children,
  isArtworkLoading = false,
}: AuthPageLayoutProps) {
  const theme = useTheme();
  const background = theme.tokens.background.primary;
  const location = useLocation();
  const outlet = useOutlet();
  const pageKey = location.pathname.split('/').slice(0, 3).join('/');

  // iOS Safari fills the space around its floating controls with the body's
  // background, so match the auth pages while they're on screen.
  useLayoutEffect(() => {
    document.body.style.background = background;
    return () => {
      document.body.style.removeProperty('background');
    };
  }, [background]);

  return (
    <AuthPageLoadingProvider>
      {isPageLoading => {
        const isLoading = isPageLoading || isArtworkLoading;

        return (
          <Fragment>
            <Container
              visibility={isLoading ? 'hidden' : 'visible'}
              pointerEvents={isLoading ? 'none' : 'auto'}
              aria-hidden={isLoading}
            >
              {children({
                header: <IconSentry size="xl" />,
                isLoading,
                content: (
                  <AnimatePresence initial={false} mode="wait">
                    <AuthPageContent key={pageKey}>{outlet}</AuthPageContent>
                  </AnimatePresence>
                ),
              })}
            </Container>
            {isLoading && (
              <Flex
                position="fixed"
                inset="0"
                align="center"
                justify="center"
                background="secondary"
              >
                <InitialLoadingIndicator
                  fallback={<LoadingIndicator style={{margin: 0}} />}
                />
              </Flex>
            )}
          </Fragment>
        );
      }}
    </AuthPageLoadingProvider>
  );
}

function AuthPageContent({children}: {children: ReactNode}) {
  const theme = useTheme();
  const [topPadding, setTopPadding] = useState<string>();

  return (
    <AuthLayoutContext value={setTopPadding}>
      <MotionAuthContent
        height="100%"
        align="center"
        justify="between"
        gap="2xl"
        style={{paddingTop: topPadding}}
        initial={{opacity: 0, x: -20}}
        animate={{opacity: 1, x: 0}}
        exit={{opacity: 0, x: 20}}
        transition={theme.motion.framer.smooth.moderate}
      >
        {children}
      </MotionAuthContent>
    </AuthLayoutContext>
  );
}

const AuthContent = styled(Stack)`
  padding-top: 18vh;

  @media (prefers-reduced-motion: no-preference) {
    transition: padding-top ${p => p.theme.motion.smooth.moderate};
  }
`;

const MotionAuthContent = motion.create(AuthContent);
