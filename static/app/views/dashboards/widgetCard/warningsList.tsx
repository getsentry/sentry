import {Stack} from '@sentry/scraps/layout';

interface WarningsListProps {
  warnings: React.ReactNode[];
}

export function WarningsList({warnings}: WarningsListProps) {
  return (
    <Stack as="ul" gap="md" margin="0" padding="0" style={{listStyle: 'none'}}>
      {warnings.map((warning, i) => (
        <li key={i}>{warning}</li>
      ))}
    </Stack>
  );
}
