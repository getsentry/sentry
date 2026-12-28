import {Flex, Grid, type GridProps} from '@sentry/scraps/layout';

import {LogoSentry} from 'sentry/components/logoSentry';

interface CheckoutSuccessLayoutProps {
  children: React.ReactNode;
  header: React.ReactNode;
  background?: GridProps['background'];
}

export function CheckoutSuccessLayout({
  background = 'secondary',
  children,
  header,
}: CheckoutSuccessLayoutProps) {
  return (
    <Grid columns="1fr" rows="max-content 1fr" minHeight="100vh" background={background}>
      {header}
      <Flex height="100%" align="center" justify="center" edgeGutter="0">
        {children}
      </Flex>
    </Grid>
  );
}

export function CheckoutSuccessHeader() {
  return (
    <Flex
      as="header"
      width="100%"
      justify="center"
      background="primary"
      borderBottomColor="primary"
      edgeGutter="0"
    >
      <Flex width="100%" justify="start" padding="2xl" maxWidth="1440px">
        <LogoSentry />
      </Flex>
    </Flex>
  );
}
