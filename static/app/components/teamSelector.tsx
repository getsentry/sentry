import {useCallback, useEffect, useMemo} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {useDebouncedCallback} from '@tanstack/react-pacer';
import type {DistributedOmit} from 'type-fest';

import {Container} from '@sentry/scraps/layout';
import type {ControlProps, SelectValue} from '@sentry/scraps/select';
import {Select, createFilter} from '@sentry/scraps/select';

import {openCreateTeamModal} from 'sentry/actionCreators/modal';
import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {Team} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useTeams} from 'sentry/utils/useTeams';
import {useTeamsById} from 'sentry/utils/useTeamsById';

import {IdBadge} from './idBadge';

const CREATE_TEAM_VALUE = 'CREATE_TEAM_VALUE';

const optionFilter = createFilter();

const filterOption = (candidate: Parameters<typeof optionFilter>[0], input: string) =>
  // Never filter out the create team option
  candidate.value === CREATE_TEAM_VALUE || optionFilter(candidate, input);

type Props = DistributedOmit<
  ControlProps<string | null, TeamOption>,
  'onChange' | 'options'
> & {
  onChange: (value: any) => void;
  /**
   * Controls whether the dropdown allows to create a new team
   */
  allowCreate?: boolean;
  /**
   * Flag that indicates whether to filter teams to only show teams that the user is a member of
   */
  filterByUserMembership?: boolean;
  /**
   * Function to control whether a team should be shown in the dropdown
   */
  teamFilter?: (team: Team) => boolean;
  /**
   * Controls whether the value in the dropdown is a team id or team slug
   */
  useId?: boolean;
  /**
   * Flag that lets the caller decide to use the team value by default if there is only one option
   */
  useTeamDefaultIfOnlyOne?: boolean;
};

type TeamActor = {id: string; name: string; type: 'team'};

export interface TeamOption extends SelectValue<string | null> {
  actor: TeamActor | null;
  searchKey: string;
}

export function TeamSelector(props: Props) {
  const organization = useOrganization();
  const {
    allowCreate,
    filterByUserMembership = false,
    leadingItems,
    styles: stylesProp,
    onChange,
    useTeamDefaultIfOnlyOne = false,
    ...extraProps
  } = props;
  const {teamFilter, multiple, value, useId} = props;

  const {teams: initialTeams, fetching, onSearch} = useTeams();

  // The initial team list is paginated, so saved selections may not be loaded yet.
  const selectedTeamsQuery = useMemo(() => {
    const values = Array.isArray(value) ? value : [value];
    const selectedValues = values.filter(defined).map(String);
    const teamValues = selectedValues.filter(
      team => team !== '' && team !== CREATE_TEAM_VALUE
    );

    return useId ? {ids: teamValues} : {slugs: teamValues};
  }, [useId, value]);
  const {isLoading: loadingSelectedTeams} = useTeamsById(selectedTeamsQuery);

  const canCreateTeam = organization?.access?.includes('project:admin') ?? false;

  const createTeamOption = useCallback(
    (team: Team): TeamOption => ({
      value: useId ? team.id : team.slug,
      label: `#${team.slug}`,
      leadingItems: <IdBadge team={team} hideName />,
      searchKey: team.slug,
      actor: {type: 'team', id: team.id, name: team.slug},
    }),
    [useId]
  );

  const createTeam = useCallback(
    () =>
      new Promise<TeamOption>(resolve => {
        openCreateTeamModal({
          organization,
          onClose: team => {
            resolve(createTeamOption(team));
          },
        });
      }),
    [createTeamOption, organization]
  );

  const handleChange = useCallback(
    (newValue: TeamOption | TeamOption[]) => {
      if (Array.isArray(newValue)) {
        const options = newValue;
        const shouldCreate = options.find(option => option.value === CREATE_TEAM_VALUE);
        if (shouldCreate) {
          createTeam().then(newTeamOption => {
            onChange?.([
              ...options.filter(option => option.value !== CREATE_TEAM_VALUE),
              newTeamOption,
            ]);
          });
        } else {
          onChange?.(options);
        }
        return;
      }

      const option = newValue;
      if (option.value === CREATE_TEAM_VALUE) {
        createTeam().then(newTeamOption => {
          onChange(newTeamOption);
        });
      } else {
        onChange?.(option);
      }
    },
    [createTeam, onChange]
  );

  const options = useMemo(() => {
    const teams = filterByUserMembership
      ? initialTeams.filter(team => team.isMember)
      : initialTeams;
    const filteredTeams = teamFilter ? teams.filter(teamFilter) : teams;

    const createOption = {
      value: CREATE_TEAM_VALUE,
      label: t('Create team'),
      leadingItems: <IconAdd />,
      searchKey: 'create',
      actor: null,
      disabled: !canCreateTeam,
      'data-test-id': 'create-team-option',
    };

    return [
      ...(allowCreate ? [createOption] : []),
      ...filteredTeams.map(createTeamOption),
    ];
  }, [
    teamFilter,
    initialTeams,
    filterByUserMembership,
    canCreateTeam,
    allowCreate,
    createTeamOption,
  ]);

  const handleInputChange = useDebouncedCallback(
    (search: string) => void onSearch(search),
    {wait: DEFAULT_DEBOUNCE_DURATION}
  );

  const styles = useMemo(() => ({...stylesProp}), [stylesProp]);

  const showPlaceholderAvatar =
    !multiple && !options.some(option => option.value === value);

  useEffect(() => {
    // Only take action after we've finished loading the teams
    if (fetching || loadingSelectedTeams) {
      return;
    }

    // If there is only one team, and our flow wants to enable using that team as a default, update the parent state
    const onlyOption = options[0];
    const hasSelection = Array.isArray(value)
      ? value.length > 0
      : defined(value) && value !== '';
    if (!hasSelection && options.length === 1 && onlyOption && useTeamDefaultIfOnlyOne) {
      handleChange(multiple ? options : onlyOption);
    }
    // We only want to do this once when the component is finished loading for teams and mounted.
    // If the user decides they do not want the default, we should not add the default value back.
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [fetching, loadingSelectedTeams, useTeamDefaultIfOnlyOne]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Select
      options={options}
      onInputChange={handleInputChange}
      filterOption={filterOption}
      leadingItems={
        leadingItems ??
        (showPlaceholderAvatar ? (
          <Container
            aria-hidden
            width="24px"
            height="24px"
            background="secondary"
            radius="xs"
          />
        ) : undefined)
      }
      styles={styles}
      loading={fetching || loadingSelectedTeams}
      onChange={handleChange as never}
      {...extraProps}
    />
  );
}
