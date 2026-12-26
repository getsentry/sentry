import {Text} from '@sentry/scraps/text';

/** The reason the backend rejected a section of the widget. */
export function SectionError({message}: {message: string | undefined}) {
  if (!message) {
    return null;
  }

  return (
    <Text as="p" role="alert" size="sm" variant="danger">
      {message}
    </Text>
  );
}
