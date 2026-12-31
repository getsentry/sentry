import type {ReactNode} from 'react';
import {Fragment, useMemo} from 'react';
import styled from '@emotion/styled';
import type {LocationDescriptor} from 'history';

import {DescriptionList} from '@sentry/scraps/descriptionList';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {AnnotatedText} from 'sentry/components/events/meta/annotatedText';
import {CollapsibleValue} from 'sentry/components/structuredEventData/collapsibleValue';
import {Version} from 'sentry/components/version';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {QuickContextHoverWrapper} from 'sentry/views/discover/table/quickContext/quickContextWrapper';
import {ContextType} from 'sentry/views/discover/table/quickContext/utils';

import {ReleaseDropdownFilter} from './releaseDropdownFilter';

interface Props {
  name: string;
  values: string[];
  generateUrl?: (name: string, value: string) => LocationDescriptor;
}

const expandedViewKeys = [
  // Java, Cocoa, React Native
  'sdk.replay.maskedViewClasses',
  'sdk.replay.unmaskedViewClasses',
  // Flutter
  'sdk.replay.maskingRules',

  // Network request/response
  'sdk.replay.networkDetailAllowUrls',
  'sdk.replay.networkDetailDenyUrls',
  'sdk.replay.networkRequestHeaders',
  'sdk.replay.networkResponseHeaders',
];

const releaseKeys = ['release', 'releases'];

function renderValueList(values: ReactNode[]) {
  if (typeof values[0] === 'string') {
    return values[0];
  }
  const valueItems = values[0] as string[];

  if (!valueItems.length) {
    return;
  }

  return valueItems.map((value, index) => (
    <Fragment key={`${index}-${value}`}>
      {value}
      <br />
    </Fragment>
  ));
}

export function ReplayTagsTableRow({name, values, generateUrl}: Props) {
  const organization = useOrganization();

  const renderTagValue = useMemo(() => {
    if (releaseKeys.includes(name)) {
      return values.map((value, index) => (
        <Fragment key={`${name}-${index}-${value}`}>
          {index > 0 && ', '}
          <StyledVersionContainer>
            <ReleaseDropdownFilter version={String(value)} />
            <QuickContextHoverWrapper
              dataRow={{release: String(value)}}
              contextType={ContextType.RELEASE}
              organization={organization}
            >
              <Version
                key={index}
                version={String(value)}
                truncate={false}
                anchor={false}
              />
            </QuickContextHoverWrapper>
          </StyledVersionContainer>
        </Fragment>
      ));
    }

    if (
      expandedViewKeys.includes(name) &&
      renderValueList(values) &&
      typeof renderValueList(values) !== 'string'
    ) {
      return (
        <CollapsibleValue openTag="[" closeTag="]" path="$" noBasePadding>
          {renderValueList(values)}
        </CollapsibleValue>
      );
    }

    return values.map((value, index) => {
      const target = generateUrl?.(name, value);

      return (
        <Fragment key={`${name}-${index}-${value}`}>
          {index > 0 && ', '}
          {target ? <Link to={target}>{value}</Link> : <AnnotatedText value={value} />}
        </Fragment>
      );
    });
  }, [name, values, generateUrl, organization]);

  return (
    <Fragment>
      <DescriptionList.Term>
        <StyledTooltip title={name} showOnlyOnOverflow>
          {name}
        </StyledTooltip>
      </DescriptionList.Term>
      <DescriptionList.Details>
        <ErrorBoundary mini>
          <ValueContainer>
            <StyledTooltip
              disabled={releaseKeys.includes(name)}
              aria-label={t('Tag values')}
              title={
                expandedViewKeys.includes(name) ? (
                  <Text as="div" align="left">
                    {renderValueList(values)}
                  </Text>
                ) : (
                  renderTagValue
                )
              }
              showOnlyOnOverflow
            >
              {renderTagValue}
            </StyledTooltip>
          </ValueContainer>
        </ErrorBoundary>
      </DescriptionList.Details>
    </Fragment>
  );
}

const ValueContainer = styled('div')`
  span {
    font-size: ${p => p.theme.font.size.md};
  }
  display: flex;
  padding: ${p => p.theme.space['2xs']};
  justify-content: flex-end;
`;

const StyledTooltip = styled(Tooltip)`
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
`;

const StyledVersionContainer = styled('div')`
  display: flex;
  justify-content: flex-end;
  gap: ${p => p.theme.space.sm};

  .invisible-button {
    visibility: hidden;
  }

  &:hover {
    .invisible-button {
      visibility: visible;
    }
  }
`;
