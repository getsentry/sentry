import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';

import {getFeedbackAlertDraft} from './getFeedbackAlertDraft';

describe('getFeedbackAlertDraft', () => {
  it('falls back to a writable member project with feedback and skips multiple environments', () => {
    const draft = getFeedbackAlertDraft({
      organization: OrganizationFixture({access: ['org:read', 'alerts:read']}),
      projects: [
        ProjectFixture({id: '1', hasFeedbacks: true, access: ['project:read']}),
        ProjectFixture({id: '2', hasFeedbacks: false, access: ['alerts:write']}),
        ProjectFixture({id: '3', hasFeedbacks: true, access: ['alerts:write']}),
      ],
      selection: PageFiltersFixture({
        projects: [ALL_ACCESS_PROJECTS],
        environments: ['production', 'staging'],
      }),
    });

    expect(draft.projectIds).toEqual(['3']);
    expect(draft.allProjects).toBeUndefined();
    expect(draft.environment).toBeNull();
  });
});
