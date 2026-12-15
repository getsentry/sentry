import {Tag} from '@sentry/scraps/badge';
import {Text} from '@sentry/scraps/text';

interface GroupStatusBadgeProps {
  children: string;
  fontSize?: 'sm' | 'md';
}

/**
 * A styled tag shared between the inbox reason badge and the status badge.
 */
export function GroupStatusTag({fontSize = 'sm', children}: GroupStatusBadgeProps) {
  return (
    <Tag variant="muted">
      <Text size={fontSize} variant="inherit" ellipsis>
        {children}
      </Text>
    </Tag>
  );
}
