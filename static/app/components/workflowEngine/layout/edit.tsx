import styled from '@emotion/styled';

import type {CSS} from '@sentry/scraps/cssTypes';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import * as Layout from 'sentry/components/layouts/thirds';
import {HeaderActions} from 'sentry/components/layouts/thirds';
import {FullHeightForm} from 'sentry/components/workflowEngine/form/fullHeightForm';
import {StickyFooter} from 'sentry/components/workflowEngine/ui/footer';

interface EditLayoutProps {
  /**
   * The main content for this page
   * Expected to include `<EditLayout.Body>`, `<EditLayout.Header>`, and `<EditLayout.Footer>` components.
   */
  children: React.ReactNode;
}

function EditLayoutComponent({children}: EditLayoutProps) {
  return (
    <FullHeightForm>
      <Stack flex="unset">{children}</Stack>
    </FullHeightForm>
  );
}

const StyledLayoutHeader = styled(Layout.Header)`
  background-color: ${p => p.theme.tokens.background.primary};
`;

const HeaderInner = styled(Container)`
  grid-template-columns: minmax(0, 1fr) auto;
`;

interface RequiredChildren {
  children: React.ReactNode;
}

interface HeaderProps extends RequiredChildren {
  noActionWrap?: boolean;
}

function Header({
  children,
  noActionWrap,
  maxWidth,
}: HeaderProps & {maxWidth?: CSS['maxWidth']}) {
  return (
    <StyledLayoutHeader noActionWrap={noActionWrap}>
      <HeaderInner
        display={{zero: 'contents', '3xl': 'grid'}}
        maxWidth={maxWidth}
        width="100%"
      >
        {children}
      </HeaderInner>
    </StyledLayoutHeader>
  );
}

function HeaderContent({children}: RequiredChildren) {
  return <Layout.HeaderContent>{children}</Layout.HeaderContent>;
}

function Actions({children}: RequiredChildren) {
  return (
    <HeaderActions>
      <Flex gap="sm">{children}</Flex>
    </HeaderActions>
  );
}

function HeaderFields({children}: RequiredChildren) {
  return (
    <Stack gap="md" column="1 / -1">
      {children}
    </Stack>
  );
}

function Body({children, maxWidth}: RequiredChildren & {maxWidth?: CSS['maxWidth']}) {
  return (
    <Stack
      flexGrow={1}
      gap="2xl"
      padding="0"
      margin={{zero: 'xl', '3xl': '2xl 3xl'}}
      maxWidth={maxWidth}
    >
      <Layout.Main width="full">{children}</Layout.Main>
    </Stack>
  );
}

interface FooterProps extends RequiredChildren {
  label?: string;
  maxWidth?: CSS['maxWidth'];
}

function Footer({children, label, maxWidth}: FooterProps) {
  return (
    <StickyFooter>
      <Flex maxWidth={maxWidth} align="center" gap="md" justify="end">
        {label && (
          <Text variant="muted" size="md">
            {label}
          </Text>
        )}
        <Flex gap="md" flex={label ? undefined : 1} justify="end">
          {children}
        </Flex>
      </Flex>
    </StickyFooter>
  );
}

export const EditLayout = Object.assign(EditLayoutComponent, {
  Header,
  HeaderContent,
  Actions,
  HeaderFields,
  Body,
  Footer,
});
