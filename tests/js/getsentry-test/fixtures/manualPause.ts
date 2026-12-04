import type {ManualPause} from 'getsentry/types';

export function ManualPauseFixture(params: Partial<ManualPause> = {}): ManualPause {
  return {
    id: '1',
    project: {id: '1', slug: 'frontend'},
    category: 'replay',
    reason: 'project_category_pause',
    dateCreated: '2026-12-02T10:00:00Z',
    ...params,
  };
}

export function OrganizationManualPauseFixture(
  params: Partial<ManualPause> = {}
): ManualPause {
  return ManualPauseFixture({
    id: '100',
    project: null,
    category: null,
    reason: 'organization_pause',
    dateCreated: '2026-12-01T10:00:00Z',
    ...params,
  });
}
