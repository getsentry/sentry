import {useTheme, type Theme} from '@emotion/react';
import {IconNot} from '@sentry/icons/not';
import moment from 'moment-timezone';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {DescriptionList} from '@sentry/scraps/descriptionList';
import {Container, Flex} from '@sentry/scraps/layout';
import {ExternalLink, Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';

import type {UserIdentityConfig} from 'sentry/types/auth';
import {UserIdentityCategory, UserIdentityStatus} from 'sentry/types/auth';
import type {InternalAppApiToken, User} from 'sentry/types/user';
import {API_TOKEN_COLUMNS, ApiTokenRow} from 'sentry/views/settings/account/apiTokenRow';

import {DetailLabel} from 'admin/components/detailLabel';
import {DetailsContainer, DetailsHeading} from 'admin/components/detailsContainer';
import {prettyDate} from 'admin/utils';

type Props = {
  identities: UserIdentityConfig[];
  onAuthenticatorRemove: (auth: NonNullable<User['authenticators']>[number]) => void;
  onIdentityDisconnect: (identity: UserIdentityConfig) => void;
  revokeToken: (token: InternalAppApiToken) => void;
  tokens: InternalAppApiToken[];
  user: User;
};

function identityLabel(identity: UserIdentityConfig, theme: Theme) {
  if (identity.category === UserIdentityCategory.ORG_IDENTITY) {
    return (
      <Link
        to={`/_admin/customers/${identity.organization!.slug}/`}
        style={{fontWeight: theme.font.weight.sans.regular}}
      >
        {identity.organization!.slug}
      </Link>
    );
  }

  let text: string;
  if (
    identity.category === UserIdentityCategory.GLOBAL_IDENTITY ||
    identity.category === UserIdentityCategory.GITHUB_COPILOT_IDENTITY
  ) {
    text = identity.isLogin ? 'Global Login' : 'App Integration';
  } else if (identity.category === UserIdentityCategory.SOCIAL_IDENTITY) {
    text = 'Legacy Integration';
  } else {
    text = identity.category;
  }
  return <span style={{fontVariant: 'small-caps'}}>{text}</span>;
}

export function UserOverview({
  user,
  identities,
  tokens,
  onAuthenticatorRemove,
  onIdentityDisconnect,
  revokeToken,
}: Props) {
  const theme = useTheme();
  const sendgridFilters = [
    {val: [user.email], selectedFieldName: 'to_email', comparisonType: 'Is'},
  ];
  const sendgridUrl = `https://app.sendgrid.com/email_activity?filters=${encodeURIComponent(JSON.stringify(sendgridFilters))}`;
  const sentryUrl = `https://sentry.sentry.io/issues/?project=1&project=11276&query=${encodeURIComponent('user.email:' + user.email)}`;
  return (
    <DetailsContainer>
      <div>
        <DescriptionList gap="md">
          <DetailLabel title="Status">
            {user.isSuspended ? 'Suspended' : user.isActive ? 'Active' : 'Disabled'}
          </DetailLabel>
          <DetailLabel title="Email">
            <ExternalLink href={`mailto:${user.email}`}>{user.email}</ExternalLink>
          </DetailLabel>
          <DetailLabel title="ID">{user.id}</DetailLabel>
          <DetailLabel title="Username">{user.username}</DetailLabel>
          <DetailLabel title="Managed" yesNo={user.isManaged} />
          <DetailLabel title="hasAuthPassword" yesNo={user.hasPasswordAuth} />
          <DetailLabel title="Joined">{moment(user.dateJoined).fromNow()}</DetailLabel>
          <DetailLabel title="Last Login">{moment(user.lastLogin).fromNow()}</DetailLabel>
          <DetailLabel title="Last Active">
            {user.lastActive ? moment(user.lastActive).fromNow() : null}
          </DetailLabel>
          <DetailLabel title="Logs">
            <ExternalLink href={sentryUrl}>Sentry</ExternalLink> |{' '}
            <ExternalLink href={sendgridUrl}>SendGrid</ExternalLink>
          </DetailLabel>
        </DescriptionList>
        <DetailsHeading>Admin</DetailsHeading>
        <DescriptionList gap="md">
          <DetailLabel title="Superuser" yesNo={user.isSuperuser} />
          <DetailLabel title="Staff" yesNo={user.isStaff} />
          <DetailLabel title="Permissions">
            {Array.from(user.permissions).map(p => (
              <Tag key={p} variant="muted">
                {p}
              </Tag>
            ))}
          </DetailLabel>
        </DescriptionList>
      </div>
      <Container minWidth={0}>
        <DetailsHeading>Identities</DetailsHeading>
        {identities?.length ? (
          <DescriptionList gap="md">
            {identities.map(identity => (
              <DetailLabel key={identity.id} title={identity.provider.name}>
                <Flex justify="between">
                  <div>{identityLabel(identity, theme)}</div>
                  <Button
                    icon={<IconNot />}
                    variant="danger"
                    size="xs"
                    tooltipProps={{title: 'Disconnect Identity'}}
                    onClick={() => onIdentityDisconnect(identity)}
                    aria-label="Disconnect Identity"
                    disabled={
                      identity.status !== UserIdentityStatus.CAN_DISCONNECT &&
                      identity.category !== UserIdentityCategory.ORG_IDENTITY
                    }
                  />
                </Flex>

                <small>{identity.name}</small>
                <br />
                {(identity.dateVerified || identity.dateAdded) && (
                  <small style={{color: '#999999'}}>
                    {identity.dateVerified
                      ? `Verified ${prettyDate(identity.dateVerified)}`
                      : `Added ${prettyDate(identity.dateAdded)}`}
                  </small>
                )}
              </DetailLabel>
            ))}
          </DescriptionList>
        ) : (
          <p>
            <em>
              <small>No identities linked.</small>
            </em>
          </p>
        )}
        <DetailsHeading>Authenticators</DetailsHeading>
        {user.authenticators?.length ? (
          <DescriptionList gap="md">
            {user.authenticators.map(auth => (
              <DetailLabel title={auth.type} key={auth.id}>
                <Flex justify="between">
                  <div>{auth.name}</div>
                  <Button
                    icon={<IconNot />}
                    variant="danger"
                    size="xs"
                    tooltipProps={{title: 'Remove Authenticator'}}
                    onClick={() => onAuthenticatorRemove(auth)}
                    aria-label="Remove Authenticator"
                  />
                </Flex>
                <small style={{color: '#999999'}}>
                  Last used {auth.dateUsed ? prettyDate(auth.dateUsed) : 'never'}
                </small>
              </DetailLabel>
            ))}
          </DescriptionList>
        ) : (
          <p>
            <em>
              <small>No authenticators attached.</small>
            </em>
          </p>
        )}
        <DetailsHeading>Auth Tokens</DetailsHeading>
        {tokens.length ? (
          <Table
            scrollable
            columns={API_TOKEN_COLUMNS}
            header={
              <Table.HeaderRow>
                <Table.HeaderCell>Token</Table.HeaderCell>
                <Table.HeaderCell>Created On</Table.HeaderCell>
                <Table.HeaderCell>Scopes</Table.HeaderCell>
                <Table.HeaderCell />
              </Table.HeaderRow>
            }
          >
            {tokens.map(token => (
              <ApiTokenRow
                key={token.id}
                token={token}
                onRemove={revokeToken}
                onRemoveConfirmMessage="Are you sure you want to revoke this user's token? Doing so may break user's applications, and should usually only be done if the token has been leaked."
              />
            ))}
          </Table>
        ) : (
          <p>
            <em>
              <small>No auth tokens created.</small>
            </em>
          </p>
        )}
      </Container>
    </DetailsContainer>
  );
}
