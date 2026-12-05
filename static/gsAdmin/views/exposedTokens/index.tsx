import {useRef, useState} from 'react';
import styled from '@emotion/styled';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {Input} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import {PageHeader} from 'admin/components/pageHeader';
import {hashTokens, type HashedToken} from 'admin/views/exposedTokens/hashTokens';

// Matches MAX_TOKENS_PER_REQUEST on the server.
const CHUNK_SIZE = 100;

type TokenResult = {
  cell: string | null;
  organizationId: number | null;
  outcome: string;
  tokenType: string;
};

type NoticeSummary = {failed: number; noRecipients: number; sent: number};

type Run = {
  dryRun: boolean;
  processed: number;
  results: TokenResult[];
  total: number;
  error?: boolean;
};

function summarize(results: TokenResult[]) {
  const counts = new Map<string, number>();
  for (const r of results) {
    const key = [r.outcome, r.tokenType, r.cell ?? '-'].join('|');
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return Array.from(counts.entries(), ([key, count]) => {
    const [outcome, tokenType, cell] = key.split('|');
    return {outcome, tokenType, cell, count};
  }).sort((a, b) =>
    `${a.outcome}${a.tokenType}${a.cell}`.localeCompare(
      `${b.outcome}${b.tokenType}${b.cell}`
    )
  );
}

export function ExposedTokens() {
  const fileInput = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [tokens, setTokens] = useState<HashedToken[]>([]);
  const [reference, setReference] = useState('');
  const [sourceNote, setSourceNote] = useState('');
  const [run, setRun] = useState<Run | null>(null);
  const [checkedKey, setCheckedKey] = useState<string | null>(null);
  const [revoked, setRevoked] = useState(false);
  const [notices, setNotices] = useState<NoticeSummary | null>(null);
  const [busy, setBusy] = useState(false);

  // A dry run only clears the way for the same file and reference.
  const runKey = `${fileName}|${reference.trim()}|${tokens.length}`;

  async function handleFile(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    // The plaintext is only held here, long enough to hash it.
    event.target.value = '';
    if (!file) {
      return;
    }
    setTokens(await hashTokens(await file.text()));
    setFileName(file.name);
    setRun(null);
    setCheckedKey(null);
    setRevoked(false);
    setNotices(null);
  }

  async function revoke(dryRun: boolean) {
    setBusy(true);
    setNotices(null);
    const results: TokenResult[] = [];
    setRun({dryRun, processed: 0, total: tokens.length, results});
    try {
      for (let start = 0; start < tokens.length; start += CHUNK_SIZE) {
        const response = await fetchMutation<{results: TokenResult[]}>({
          url: getApiUrl('/internal/security/exposed-tokens/revoke/'),
          method: 'POST',
          data: {
            reference: reference.trim(),
            source_note: sourceNote.trim(),
            dry_run: dryRun,
            tokens: tokens.slice(start, start + CHUNK_SIZE),
          },
        });
        results.push(...response.results);
        setRun({dryRun, processed: results.length, total: tokens.length, results});
      }
      if (dryRun) {
        setCheckedKey(runKey);
      } else {
        setRevoked(true);
      }
    } catch {
      setRun({
        dryRun,
        processed: results.length,
        total: tokens.length,
        results,
        error: true,
      });
      toast.error(
        dryRun
          ? 'Dry run failed.'
          : 'Revocation stopped. Tokens already revoked stay revoked; running it again is safe.'
      );
    }
    setBusy(false);
  }

  async function sendNotices() {
    setBusy(true);
    try {
      setNotices(
        await fetchMutation<NoticeSummary>({
          url: getApiUrl('/internal/security/exposed-tokens/notices/'),
          method: 'POST',
          data: {reference: reference.trim(), dry_run: false},
        })
      );
    } catch {
      toast.error(
        'Sending notices failed. Sending again only sends what is still pending.'
      );
    }
    setBusy(false);
  }

  const ready = tokens.length > 0 && reference.trim() !== '' && !busy;

  return (
    <div>
      <PageHeader title="Exposed Tokens" />
      <Stack gap="lg" align="stretch">
        <Text as="p" variant="muted">
          Revoke Sentry tokens reported as exposed, then notify the affected organization
          owners and users. Tokens are hashed in your browser; only the hashes are sent.
        </Text>
        <Alert.Container>
          <Alert variant="warning">
            Revoking breaks anything still using these tokens. Run a dry run first and
            check the counts.
          </Alert>
        </Alert.Container>
        <Container background="secondary" borderColor="primary" radius="md" padding="lg">
          <Stack gap="md" align="stretch">
            <label htmlFor="reference">Reference (ticket key)</label>
            <Input
              id="reference"
              value={reference}
              maxLength={256}
              onChange={e => setReference(e.target.value)}
            />
            <label htmlFor="source-note">
              Internal note on where the tokens were found (stored, never emailed; never
              name the reporter)
            </label>
            <Input
              id="source-note"
              value={sourceNote}
              onChange={e => setSourceNote(e.target.value)}
            />
            <input
              ref={fileInput}
              type="file"
              aria-label="Token file"
              accept=".txt,.csv"
              onChange={handleFile}
              hidden
            />
            <Flex gap="md" align="center">
              <Button size="sm" onClick={() => fileInput.current?.click()}>
                Choose token file
              </Button>
              {fileName && (
                <Text>
                  {fileName}: {tokens.length} unique token(s) found
                </Text>
              )}
            </Flex>
            <Text size="sm" variant="muted">
              Plain text or CSV. Tokens are found anywhere in the file; any 64-character
              hex string is read as a legacy personal token.
            </Text>
            <Flex gap="md">
              <Button disabled={!ready} onClick={() => revoke(true)}>
                Dry run
              </Button>
              <Button
                variant="danger"
                disabled={!ready || checkedKey !== runKey || revoked}
                onClick={() =>
                  openConfirmModal({
                    message: `Revoke ${tokens.length} token(s) under ${reference.trim()}? Nobody is notified until you send notices.`,
                    confirmText: 'Revoke',
                    priority: 'danger',
                    onConfirm: () => revoke(false),
                  })
                }
              >
                Revoke
              </Button>
              <Button
                disabled={!revoked || busy || notices !== null}
                onClick={() =>
                  openConfirmModal({
                    message: `Email the owners of every token revoked under ${reference.trim()}?`,
                    confirmText: 'Send notices',
                    onConfirm: sendNotices,
                  })
                }
              >
                Send notices
              </Button>
            </Flex>
          </Stack>
        </Container>
        {run && (
          <Stack gap="md" align="stretch">
            <Heading as="h3">
              {run.dryRun ? 'Dry run' : 'Revocation'}: {run.processed} of {run.total}{' '}
              token(s) processed
            </Heading>
            {run.error && (
              <Text variant="danger">
                Stopped early. The table shows the tokens processed before the error.
              </Text>
            )}
            <ResultsTable
              header={
                <SimpleTable.HeaderRow>
                  <SimpleTable.HeaderCell>Outcome</SimpleTable.HeaderCell>
                  <SimpleTable.HeaderCell>Type</SimpleTable.HeaderCell>
                  <SimpleTable.HeaderCell>Cell</SimpleTable.HeaderCell>
                  <SimpleTable.HeaderCell>Count</SimpleTable.HeaderCell>
                </SimpleTable.HeaderRow>
              }
            >
              {summarize(run.results).map(row => (
                <SimpleTable.Row key={`${row.outcome}${row.tokenType}${row.cell}`}>
                  <SimpleTable.RowCell>{row.outcome}</SimpleTable.RowCell>
                  <SimpleTable.RowCell>{row.tokenType}</SimpleTable.RowCell>
                  <SimpleTable.RowCell>{row.cell}</SimpleTable.RowCell>
                  <SimpleTable.RowCell>{row.count}</SimpleTable.RowCell>
                </SimpleTable.Row>
              ))}
            </ResultsTable>
          </Stack>
        )}
        {notices && (
          <Text>
            Sent {notices.sent} notice(s). {notices.noRecipients} org(s) or user(s) have
            no one to notify.
            {notices.failed > 0 &&
              ` ${notices.failed} failed to queue; send again to retry them.`}
          </Text>
        )}
      </Stack>
    </div>
  );
}

const ResultsTable = styled(SimpleTable)`
  grid-template-columns: 2fr 1fr 1fr 1fr;
`;
