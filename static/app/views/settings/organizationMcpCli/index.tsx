import {Fragment} from 'react';

import {LinkButton} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Container, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TextCopyInput} from 'sentry/components/textCopyInput';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

export default function OrganizationMcpCli() {
  const organization = useOrganization();
  const orgScopedMcpUrl = `https://mcp.sentry.dev/mcp/${organization.slug}`;
  const projectScopedMcpUrl = `${orgScopedMcpUrl}/your-project`;
  const cliMcpScope = `${organization.slug}/`;
  const cliMcpConfig = `{
  "mcpServers": {
    "sentry": {
      "command": "sentry",
      "args": ["mcp", ${JSON.stringify(cliMcpScope)}]
    }
  }
}`;

  return (
    <Fragment>
      <SentryDocumentTitle title={t('MCP & CLI')} orgSlug={organization.slug} />
      <SettingsPageHeader
        title={t('MCP & CLI')}
        subtitle={t(
          'Connect to Sentry from AI-powered development tools and your terminal.'
        )}
      />

      <Stack gap="xl">
        <Container padding="xl" borderColor="primary" radius="md">
          <Stack gap="lg">
            <Heading as="h3">{t('MCP Server')}</Heading>
            <Text variant="muted" size="lg">
              {t(
                'Connect AI assistants to Sentry for searching errors, analyzing performance, triaging issues, and managing projects via the Model Context Protocol. Add this URL as a streamable HTTP MCP server in your client.'
              )}
            </Text>
            <TextCopyInput>https://mcp.sentry.dev/mcp</TextCopyInput>
            <Text variant="muted">
              {t(
                'You can scope the connection to a specific organization or project. Scoping to a project is recommended when possible — it sets defaults automatically and hides unnecessary discovery tools.'
              )}
            </Text>
            <TextCopyInput>{orgScopedMcpUrl}</TextCopyInput>
            <TextCopyInput>{projectScopedMcpUrl}</TextCopyInput>
            <div>
              <LinkButton
                href="https://mcp.sentry.dev/?utm_source=sentry-mcp-settings-docs-btn"
                external
                variant="secondary"
              >
                {t('MCP Documentation')}
              </LinkButton>
            </div>
          </Stack>
        </Container>

        <Container padding="xl" borderColor="primary" radius="md">
          <Stack gap="lg">
            <Heading as="h3">{t('Sentry CLI')}</Heading>
            <Text variant="muted" size="lg">
              {t(
                'A command-line tool for developers and agents. Browse issues, get AI-powered root cause analysis, autodetect your project, and pipe structured output to your favorite tools.'
              )}
            </Text>
            <TextCopyInput>curl https://cli.sentry.dev/install -fsS | bash</TextCopyInput>
            <TextCopyInput>sentry auth login</TextCopyInput>
            <Text variant="muted">
              {t(
                'Then register the CLI as a local MCP server. It uses your CLI login, so the MCP config needs no token.'
              )}
            </Text>
            <TextCopyInput>{`claude mcp add sentry -- sentry mcp ${cliMcpScope}`}</TextCopyInput>
            <Text variant="muted">{t('Other MCP clients take the same command:')}</Text>
            <CodeBlock language="json">{cliMcpConfig}</CodeBlock>
            <div>
              <LinkButton href="https://cli.sentry.dev" external variant="secondary">
                {t('CLI Documentation')}
              </LinkButton>
            </div>
          </Stack>
        </Container>
      </Stack>
    </Fragment>
  );
}
