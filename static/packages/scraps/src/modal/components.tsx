import type * as React from 'react';
import {css, type Theme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';

import type {ButtonProps} from '@sentry/scraps/button';
import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

function CloseButton(p: Omit<ButtonProps, 'aria-label'>) {
  const {t} = useTranslation();

  return (
    <Button
      aria-label={t('Close Modal')}
      size="xs"
      icon={<IconClose size="xs" />}
      variant="transparent"
      {...p}
    />
  );
}

export const ModalBody = styled('section')`
  font-size: ${p => p.theme.font.size.md};

  p:last-child {
    margin-bottom: 0;
  }

  img {
    max-width: 100%;
  }
`;

export const ModalFooter = styled((props: React.HTMLAttributes<HTMLElement>) => {
  return (
    <Flex
      {...props}
      as="footer"
      justify="end"
      align="center"
      gap="md"
      borderTopColor="primary"
      padding={{zero: '2xl xl', '3xl': '2xl 3xl'}}
      css={(theme: Theme) => css`
        margin: ${theme.space['2xl']} -${theme.space['2xl']} -${theme.space['3xl']};

        @container (min-width: ${theme.container['3xl']}) {
          margin-right: -${theme.space['3xl']};
          margin-left: -${theme.space['3xl']};
        }
      `}
    />
  );
})``;

type ModalHeaderProps = Omit<
  React.HTMLAttributes<HTMLElement>,
  'title' | 'id' | 'aria-label'
> &
  (
    | {
        /** Renders the heading and names the dialog. */
        title: string;
        'aria-label'?: never;
        /** Renders a line under the title and describes the dialog. */
        description?: string;
      }
    | {
        /**
         * Names the dialog for screen readers without drawing a header. Use it
         * in modals with their own layout and close button.
         */
        'aria-label': string;
        description?: never;
        title?: never;
      }
  );

export const makeClosableHeader = (
  closeModal: (() => void) | undefined,
  titleId?: string,
  descriptionId?: string
) => {
  function ClosableHeader({
    title,
    'aria-label': ariaLabel,
    description,
    children,
    ...props
  }: ModalHeaderProps) {
    if (ariaLabel !== undefined) {
      // `aria-labelledby` reads hidden elements, so the dialog keeps its name.
      return (
        <span id={titleId} hidden>
          {ariaLabel}
        </span>
      );
    }

    return (
      <Flex
        {...props}
        as="header"
        css={(theme: Theme) => css`
          margin: -${theme.space['3xl']} -${theme.space['2xl']} ${theme.space['2xl']};

          @container (min-width: ${theme.container['3xl']}) {
            margin-right: -${theme.space['3xl']};
            margin-left: -${theme.space['3xl']};
          }

          h1,
          h2,
          h3,
          h4,
          h5,
          h6 {
            font-size: 20px;
            font-weight: ${theme.font.weight.sans.medium};
            margin-bottom: 0;
            line-height: 1.1;
          }
        `}
        justify="between"
        align="center"
        gap="md"
        position="relative"
        borderBottomColor="primary"
        padding={{zero: '2xl', '3xl': '2xl 3xl'}}
      >
        {description ? (
          <Stack gap="xs" minWidth={0}>
            <Heading as="h2" id={titleId}>
              {title}
            </Heading>
            <Text id={descriptionId} variant="muted" size="sm">
              {description}
            </Text>
          </Stack>
        ) : (
          <Heading as="h2" id={titleId}>
            {title}
          </Heading>
        )}
        {children}
        {closeModal && <CloseButton onClick={closeModal} />}
      </Flex>
    );
  }

  return ClosableHeader;
};

export const makeCloseButton = (closeModal: () => void) =>
  function (props: Omit<ButtonProps, 'aria-label'>) {
    return <CloseButton onClick={closeModal} {...props} />;
  };
