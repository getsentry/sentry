import {useCallback, useEffect, useState} from 'react';
import type {Theme} from '@emotion/react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';

import {Stack, Grid} from '@sentry/scraps/layout';
import type {StylesConfig, SelectValue} from '@sentry/scraps/select';
import {Select} from '@sentry/scraps/select';

import {RoleSelectControl} from 'sentry/components/roleSelectControl';
import {TeamSelector} from 'sentry/components/teamSelector';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {OrgRole} from 'sentry/types/roles';
import {useOrganization} from 'sentry/utils/useOrganization';

import {EmailValue} from './emailValue';
import {useInviteMembersContext} from './inviteMembersContext';
import type {InviteStatus} from './types';

type SelectOption = SelectValue<string>;

type Props = {roleDisabledUnallowed: boolean; roleOptions: OrgRole[]};

// Address lists copied from mail clients look like `Jane Doe <jane@example.com>`.
const EMAIL_PATTERN = /[^\s<>[\],;"()]+@[^\s<>[\],;"()]+/g;
const SEPARATOR_PATTERN = /[\s,;<>]/;

export function parseEmails(input: string): string[] {
  const emails = input.replace(/mailto:/gi, '').match(EMAIL_PATTERN);
  if (emails) {
    return emails;
  }
  return input.split(/[\s,;]+/).filter(Boolean);
}

function mapToOptions(values: string[]): SelectOption[] {
  return values.map(value => ({value, label: value}));
}

function EmailMultiValueLabel({
  option,
  children,
}: {
  children: React.ReactNode;
  option: SelectOption;
}) {
  const {inviteStatus} = useInviteMembersContext();
  return <EmailValue status={inviteStatus[option.value]!}>{children}</EmailValue>;
}

// If Member Invites are enabled but Open Membership is disabled, only allow members to invite to teams they are a member of
function orgOnlyAllowsMemberInvitesWithinTeam(organization: Organization): boolean {
  const isMemberInvite =
    organization.access?.includes('member:invite') &&
    !organization.access?.includes('member:admin');
  const membersCanOnlyInviteMemberTeams =
    organization.allowMemberInvite && !organization.openMembership;
  return isMemberInvite && membersCanOnlyInviteMemberTeams;
}

export function InviteRowControl({roleDisabledUnallowed, roleOptions}: Props) {
  const organization = useOrganization();
  const filterByUserMembership = orgOnlyAllowsMemberInvitesWithinTeam(organization);
  const {inviteStatus, isOverMemberLimit, pendingInvites, setEmails, setRole, setTeams} =
    useInviteMembersContext();
  const emails = [...(pendingInvites.emails ?? [])];
  const role = pendingInvites.role ?? '';
  const teams = [...(pendingInvites.teams ?? [])];

  const onChangeEmails = (opts: SelectOption[]) => {
    setEmails(opts?.map(v => v.value) ?? [], 0);
  };
  const onChangeRole = (value: SelectOption) => setRole(value?.value, 0);
  const onChangeTeams = (opts: SelectOption[]) =>
    setTeams(opts ? opts.map(v => v.value) : [], 0);

  const [inputValue, setInputValue] = useState('');

  const theme = useTheme();

  const isTeamRolesAllowedForRole = useCallback<(roleId: string) => boolean>(
    roleId => {
      const roleOptionsMap = roleOptions.reduce<Record<string, OrgRole>>(
        (rolesMap, roleOption) => ({...rolesMap, [roleOption.id]: roleOption}),
        {}
      );
      return roleOptionsMap[roleId]?.isTeamRolesAllowed ?? true;
    },
    [roleOptions]
  );
  const isTeamRolesAllowed = isTeamRolesAllowedForRole(role);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLElement>) => {
    switch (e.key) {
      case 'Enter':
      case ',':
      case ';':
      case ' ':
        e.preventDefault();
        handleInput(inputValue);
        setInputValue('');
        break;
      default:
      // do nothing.
    }
  };

  const handleInput = (input: string) => {
    const newEmails = parseEmails(input);
    if (newEmails.length > 0) {
      onChangeEmails([
        ...mapToOptions(emails),
        ...newEmails.map(email => ({label: email, value: email})),
      ]);
    }
  };

  useEffect(() => {
    if (isOverMemberLimit) {
      setRole('billing', 0);
      setTeams([], 0);
    }
  }, [isOverMemberLimit, setRole, setTeams]);

  return (
    <Stack gap="lg">
      <div>
        <Heading htmlFor="email-addresses">{t('Email addresses')}</Heading>
        <Select
          id="email-addresses"
          aria-label={t('Email Addresses')}
          placeholder={t('Enter one or more emails')}
          inputValue={inputValue}
          value={emails}
          components={{MultiValueLabel: EmailMultiValueLabel}}
          dropdownIndicator={null}
          options={mapToOptions(emails)}
          onBlur={(e: any) => {
            handleInput(e.target.value);
          }}
          styles={getStyles(theme, inviteStatus)}
          onInputChange={(value, reason) => {
            // Typed separators are caught in onKeyDown, so one here means pasted text.
            if (reason === 'input' && SEPARATOR_PATTERN.test(value)) {
              handleInput(value);
              setInputValue('');
              return;
            }
            setInputValue(value);
          }}
          onKeyDown={handleKeyDown}
          onChange={onChangeEmails}
          multiple
          creatable
          clearable
          mode="closed"
        />
      </div>
      <Grid
        align="start"
        gap="lg"
        columns={{zero: 'minmax(0, 1fr)', sm: 'repeat(2, minmax(0, 1fr))'}}
      >
        <div>
          <Heading htmlFor="role">{t('Role')}</Heading>
          <RoleSelectControl
            id="role"
            aria-label={t('Role')}
            disabled={isOverMemberLimit}
            // A search field opens the on-screen keyboard over the menu on
            // touch devices, and there are only a handful of roles.
            searchable={false}
            maxMenuWidth="trigger"
            value={role}
            roles={roleOptions}
            disableUnallowed={roleDisabledUnallowed}
            onChange={roleOption => {
              onChangeRole(roleOption);
              if (!isTeamRolesAllowedForRole(roleOption.value)) {
                onChangeTeams([]);
              }
            }}
          />
        </div>
        <div>
          <Heading htmlFor="team">{t('Add to team')}</Heading>
          <TeamSelector
            id="team"
            aria-label={t('Add to Team')}
            disabled={!isTeamRolesAllowed}
            placeholder={isTeamRolesAllowed ? t('None') : t('Role cannot join teams')}
            value={isTeamRolesAllowed ? teams : []}
            onChange={onChangeTeams}
            useTeamDefaultIfOnlyOne
            filterByUserMembership={filterByUserMembership}
            multiple
            clearable
          />
        </div>
      </Grid>
    </Stack>
  );
}

/**
 * The email select control has custom selected item states as items
 * show their delivery status after the form is submitted.
 */
function getStyles(theme: Theme, inviteStatus: InviteStatus): StylesConfig<string> {
  return {
    multiValue: (provided, {data}) => {
      const status = inviteStatus[data.value];
      return {
        ...provided,
        ...(status?.error
          ? {
              color: theme.colors.red500,
              border: `1px solid ${theme.colors.red400}`,
              backgroundColor: theme.colors.red100,
            }
          : {}),
      };
    },
    multiValueLabel: (provided, {data}) => {
      const status = inviteStatus[data.value];
      return {
        ...provided,
        pointerEvents: 'all',
        ...(status?.error ? {color: theme.colors.red500} : {}),
      };
    },
    multiValueRemove: (provided, {data}) => {
      const status = inviteStatus[data.value];
      return {
        ...provided,
        ...(status?.error
          ? {
              borderLeft: `1px solid ${theme.colors.red400}`,
              ':hover': {
                backgroundColor: theme.colors.red100,
                color: theme.colors.red500,
              },
            }
          : {}),
      };
    },
  };
}

const Heading = styled('label')`
  margin-bottom: ${p => p.theme.space.md};
  font-weight: ${p => p.theme.font.weight.sans.medium};
  text-transform: uppercase;
  font-size: ${p => p.theme.font.size.sm};
`;
