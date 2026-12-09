import {getTokenImpact} from './tokenImpact';
import type {ServiceAccount, ServiceAccountInput, ServiceAccountToken} from './types';

describe('getTokenImpact', () => {
  const now = new Date('2026-12-01T00:00:00Z');
  const account: ServiceAccount = {
    id: '10',
    name: 'deploy',
    scopes: ['org:read', 'project:read'],
    projectIds: ['1'],
    allProjects: false,
    ownerKind: 'organization',
    dateCreated: '2026-11-01T00:00:00Z',
  };
  const input: ServiceAccountInput = {
    name: 'deploy',
    scopes: ['org:read', 'project:read'],
    projectIds: [1],
    allProjects: false,
  };
  const token: ServiceAccountToken = {
    id: '5',
    name: 'ci',
    scopes: ['org:read', 'project:read', 'project:write'],
    tokenLastCharacters: 'a1b2',
    dateCreated: '2026-11-02T00:00:00Z',
    dateLastUsed: null,
    dateExpires: null,
  };

  it('returns null when nothing reaches the tokens', () => {
    expect(getTokenImpact(account, {...input, name: 'renamed'}, [token], now)).toBeNull();
    // No token was created with `event:read`, so adding or removing it changes nothing.
    expect(
      getTokenImpact(
        {...account, scopes: [...account.scopes, 'event:read']},
        input,
        [token],
        now
      )
    ).toBeNull();
    expect(getTokenImpact(account, {...input, scopes: ['org:read']}, [], now)).toBeNull();
  });

  it('lists the tokens that lose a scope', () => {
    expect(
      getTokenImpact(account, {...input, scopes: ['org:read']}, [token], now)
    ).toEqual({
      removed: [{scope: 'project:read', tokens: [token]}],
      restored: [],
      projectTokenCount: 0,
    });
  });

  it('lists the tokens that get a scope back', () => {
    expect(
      getTokenImpact(
        account,
        {...input, scopes: ['org:read', 'project:read', 'project:write']},
        [token],
        now
      )
    ).toEqual({
      removed: [],
      restored: [{scope: 'project:write', tokens: [token]}],
      projectTokenCount: 0,
    });
  });

  it('counts every token for a project change', () => {
    const other = {...token, id: '6', scopes: ['org:read']};
    expect(
      getTokenImpact(account, {...input, projectIds: [1, 2]}, [token, other], now)
    ).toEqual({removed: [], restored: [], projectTokenCount: 2});
    expect(
      getTokenImpact(account, {...input, allProjects: true, projectIds: []}, [token], now)
    ).toEqual({removed: [], restored: [], projectTokenCount: 1});
  });

  it('ignores expired tokens', () => {
    const expired = {...token, dateExpires: '2026-11-15T00:00:00Z'};
    expect(
      getTokenImpact(account, {...input, scopes: ['org:read']}, [expired], now)
    ).toBeNull();
  });
});
