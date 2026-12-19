import {Fragment} from 'react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconClose} from '@sentry/icons/close';

import {InfoText} from '@sentry/scraps/info';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

interface ScmInfoItem {
  label: string;
  tooltip?: string;
}

const SCM_INFO_SECTIONS: Array<{
  icon: React.ReactNode;
  items: ScmInfoItem[];
  title: string;
  tooltip?: string;
}> = [
  {
    title: t('How we use repository access:'),
    icon: <IconCheckmark size="xs" variant="success" aria-hidden />,
    items: [
      {label: t('Source code context'), tooltip: t('Show code around errors')},
      {
        label: t('Commit attribution'),
        tooltip: t('Identify which commit introduced an issue'),
      },
      {label: t('Issue auto assignment'), tooltip: t('Route issues by code ownership')},
      {
        label: t('AI debugging with Seer'),
        tooltip: t('Connect code to telemetry to debug and fix issues'),
      },
    ],
  },
  {
    title: t('We will never:'),
    tooltip: t(
      "If a feature needs more access to your code, we'll always ask you first. No surprises."
    ),
    icon: <IconClose size="xs" variant="danger" aria-hidden />,
    items: [
      {label: t('Train AI on your code')},
      {label: t('Merge code into your branches')},
      {label: t('Use your code for anything beyond debugging and support')},
    ],
  },
];

interface ScmRepositoryAccessInfoProps {
  /**
   * Renders each section title as a bold heading of this level, for pages
   * where the sections need to be in the document outline.
   */
  titleAs?: 'h2' | 'h3';
}

/**
 * What Sentry does with repository access, and what it never does. Renders one
 * block per section, so the parent decides how they are laid out.
 */
export function ScmRepositoryAccessInfo({titleAs}: ScmRepositoryAccessInfoProps) {
  return (
    <Fragment>
      {SCM_INFO_SECTIONS.map(section => {
        const title = section.tooltip ? (
          <InfoText
            title={section.tooltip}
            position="right"
            variant="primary"
            size="md"
            density="compressed"
            bold={titleAs !== undefined}
          >
            {section.title}
          </InfoText>
        ) : (
          <Text
            size="md"
            density="compressed"
            variant="primary"
            bold={titleAs !== undefined}
          >
            {section.title}
          </Text>
        );
        return (
          <Stack key={section.title} gap="lg">
            <Flex align="center" gap="sm">
              {titleAs ? (
                <Heading as={titleAs} size="md">
                  {title}
                </Heading>
              ) : (
                title
              )}
            </Flex>
            <Stack as="ul" gap="md" margin="0" padding="0">
              {section.items.map(item => (
                <Grid as="li" key={item.label} columns="max-content 1fr" gap="md">
                  <Flex paddingTop="2xs">{section.icon}</Flex>
                  <Flex>
                    {item.tooltip ? (
                      <InfoText
                        title={item.tooltip}
                        position="right"
                        variant="primary"
                        size="md"
                        density="comfortable"
                      >
                        {item.label}
                      </InfoText>
                    ) : (
                      <Text variant="primary" size="md" density="comfortable">
                        {item.label}
                      </Text>
                    )}
                  </Flex>
                </Grid>
              ))}
            </Stack>
          </Stack>
        );
      })}
    </Fragment>
  );
}
