import type {ManualPause} from 'getsentry/types';

export function ManualPauseFixture(params: Partial<ManualPause> = {}): ManualPause {
  return {
    id: '1',
    project: null,
    category: null,
    reason: 'organization_pause',
    dateCreated: '2026-12-01T10:00:00Z',
    ...params,
  };
}
