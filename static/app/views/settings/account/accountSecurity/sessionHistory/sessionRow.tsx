import {Stack} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {TimeSince} from 'sentry/components/timeSince';
import type {InternetProtocol} from 'sentry/types/user';

export function SessionRow({
  ipAddress,
  lastSeen,
  firstSeen,
  countryCode,
  regionCode,
}: Omit<InternetProtocol, 'id'>) {
  return (
    <Table.Row>
      <Table.RowCell>
        <Stack gap="xs">
          <Text bold wordBreak="break-word">
            {ipAddress}
          </Text>
          {countryCode && regionCode && (
            <Text size="sm">{`${countryCode} (${regionCode})`}</Text>
          )}
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        <Text size="sm">
          <TimeSince date={firstSeen} />
        </Text>
      </Table.RowCell>
      <Table.RowCell>
        <Text size="sm">
          <TimeSince date={lastSeen} />
        </Text>
      </Table.RowCell>
    </Table.Row>
  );
}
