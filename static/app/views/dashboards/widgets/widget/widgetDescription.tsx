import styled from '@emotion/styled';
import {IconInfo} from '@sentry/icons/info';

import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';

export interface WidgetDescriptionProps {
  description?: React.ReactNode;
  revealTooltip?: 'hover' | 'always';
  title?: string;
}

export function WidgetDescription(props: WidgetDescriptionProps) {
  return (
    <Tooltip
      aria-label={t('Widget description')}
      title={
        <Stack gap="xs" maxHeight="33vh" overflow="hidden">
          {props.title && <TooltipTitle>{props.title}</TooltipTitle>}
          {props.description && (
            <TooltipDescription>{props.description}</TooltipDescription>
          )}
        </Stack>
      }
      containerDisplayMode="grid"
      forceVisible={props.revealTooltip === 'always' ? true : undefined}
    >
      <TooltipButton
        aria-label={t('Widget description')}
        variant="transparent"
        size="xs"
        icon={<IconInfo size="sm" />}
      />
    </Tooltip>
  );
}

const TooltipTitle = styled('div')`
  font-weight: bold;
  font-size: ${p => p.theme.font.size.md};
  text-align: left;
`;

const TooltipDescription = styled('div')`
  font-size: ${p => p.theme.font.size.sm};
  text-align: left;
`;

// We're using a button here to preserve tab accessibility
const TooltipButton = styled(Button)`
  pointer-events: none;
  padding-top: 0;
  padding-bottom: 0;
`;
