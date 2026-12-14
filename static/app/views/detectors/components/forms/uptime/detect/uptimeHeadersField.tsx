import {useState} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {IconDelete} from '@sentry/icons/delete';

import {Button} from '@sentry/scraps/button';
import {Input} from '@sentry/scraps/input';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {uniqueId} from 'sentry/utils/guid';

type Header = [name: string, value: string];
type HeaderEntry = [id: string, ...header: Header];

interface UptimeHeadersControlProps {
  fieldProps: Pick<
    React.ComponentProps<typeof Input>,
    'aria-describedby' | 'aria-invalid' | 'disabled' | 'id' | 'name' | 'onBlur' | 'ref'
  >;
  onChange: (headers: Header[]) => void;
  value: Header[];
}

export function UptimeHeadersControl({
  fieldProps,
  value,
  onChange,
}: UptimeHeadersControlProps) {
  const {disabled, onBlur, ...firstInputProps} = fieldProps;
  const [items, setItems] = useState<HeaderEntry[]>(() =>
    value.length ? value.map(header => [uniqueId(), ...header]) : [[uniqueId(), '', '']]
  );

  function updateItems(next: HeaderEntry[]) {
    setItems(next);
    onChange(
      next
        .filter(([, name]) => name !== '')
        .map(([, name, headerValue]) => [name, headerValue])
    );
  }

  return (
    <Stack gap="md" minWidth={0} width="100%" onBlur={onBlur}>
      {items.length > 0 && (
        <Grid columns="minmax(100px, 1fr) 2fr max-content" gap="md" width="100%">
          {items.map(([id, headerName, headerValue], index) => {
            const duplicateIndex = items
              .slice(0, index + 1)
              .filter(([, name]) => name === headerName).length;
            const displayName =
              duplicateIndex === 1 ? headerName : `${headerName} (${duplicateIndex})`;

            return (
              <Grid align="center" column="1 / -1" columns="subgrid" key={id}>
                <Input
                  {...(index === 0 ? firstInputProps : undefined)}
                  monospace
                  disabled={disabled}
                  value={headerName}
                  placeholder="X-Header-Value"
                  onChange={event =>
                    updateItems(
                      items.toSpliced(index, 1, [
                        id,
                        event.target.value.replace(/[^\w-]+/g, ''),
                        headerValue,
                      ])
                    )
                  }
                  aria-label={t('Name of header %s', index + 1)}
                />
                <Input
                  monospace
                  disabled={disabled}
                  value={headerValue}
                  placeholder={t('Header Value')}
                  onChange={event =>
                    updateItems(
                      items.toSpliced(index, 1, [id, headerName, event.target.value])
                    )
                  }
                  aria-label={
                    headerName
                      ? t('Value of %s', displayName)
                      : t('Value of header %s', index + 1)
                  }
                />
                <Button
                  disabled={disabled}
                  icon={<IconDelete />}
                  size="sm"
                  variant="transparent"
                  aria-label={
                    headerName
                      ? t('Remove %s', displayName)
                      : t('Remove header %s', index + 1)
                  }
                  onClick={() => updateItems(items.toSpliced(index, 1))}
                />
              </Grid>
            );
          })}
        </Grid>
      )}
      <Flex gap="lg">
        <Button
          disabled={disabled}
          icon={<IconAdd />}
          size="sm"
          onClick={() => setItems([...items, [uniqueId(), '', '']])}
        >
          {t('Add Header')}
        </Button>
      </Flex>
    </Stack>
  );
}
