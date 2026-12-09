import {lazy, Suspense} from 'react';

import {Button} from '@sentry/scraps/button';
import type {SelectKey, SingleSelectProps} from '@sentry/scraps/compactSelect';
import {Container, Flex} from '@sentry/scraps/layout';
import type {LinkProps} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {BreadcrumbItemLink} from './breadcrumbItemLink';
import type {BreadcrumbItemSelectMenuProps} from './breadcrumbItemSelectMenu';
import {BREADCRUMB_SELECT_TRIGGER_PROPS} from './breadcrumbItemSelectTrigger';
import {BreadcrumbLeadingSlot} from './breadcrumbLeadingSlot';

// The select brings the whole listbox stack, which only pages with a select
// crumb need. `lazy` erases the generic, so it is restored here.
const BreadcrumbItemSelectMenu = lazy(() =>
  import('./breadcrumbItemSelectMenu').then(module => ({
    default: module.BreadcrumbItemSelectMenu,
  }))
) as <Value extends SelectKey>(
  props: BreadcrumbItemSelectMenuProps<Value>
) => React.ReactNode;

export type BreadcrumbItemSelectProps<Value extends SelectKey = string> = Pick<
  Extract<SingleSelectProps<Value>, {clearable?: false}>,
  'options' | 'value' | 'onChange' | 'onOpenChange' | 'search' | 'loading'
> & {
  /** Keeps the current label visible when search results omit the selected option. */
  label?: string;
  leadingGraphic?: React.ReactNode;
  to?: LinkProps['to'];
};

export function BreadcrumbItemSelect<Value extends SelectKey = string>({
  options,
  value,
  onChange,
  label,
  leadingGraphic,
  to,
  ...props
}: BreadcrumbItemSelectProps<Value>) {
  const {t} = useTranslation();
  const selected = options
    .flatMap(option => ('options' in option ? option.options : [option]))
    .find(option => option.value === value);
  const selectedLabel =
    label ?? (typeof selected?.label === 'string' ? selected.label : String(value));

  return (
    <Flex as="span" align="center" gap="xs" flexShrink={0}>
      {to === undefined ? (
        <Flex as="span" align="center" gap="sm" height="32px" minWidth="32px">
          {leadingGraphic && (
            <BreadcrumbLeadingSlot>{leadingGraphic}</BreadcrumbLeadingSlot>
          )}
          <Container minWidth={0}>
            <Text ellipsis variant="muted">
              {selectedLabel}
            </Text>
          </Container>
        </Flex>
      ) : (
        <BreadcrumbItemLink
          label={selectedLabel}
          leadingGraphic={leadingGraphic}
          to={to}
        />
      )}
      <Suspense
        fallback={
          <Button
            {...BREADCRUMB_SELECT_TRIGGER_PROPS}
            aria-label={t('Switch %s', selectedLabel)}
            aria-haspopup="listbox"
          />
        }
      >
        <BreadcrumbItemSelectMenu
          {...props}
          options={options}
          value={value}
          onChange={onChange}
          triggerLabel={t('Switch %s', selectedLabel)}
        />
      </Suspense>
    </Flex>
  );
}
