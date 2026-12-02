import {CommitAuthorFixture} from 'sentry-fixture/commitAuthor';
import {DeployFixture} from 'sentry-fixture/deploy';
import {ReleaseFixture} from 'sentry-fixture/release';

import {describeRelease} from './describeRelease';

const VERSION = 'frontend@8dbd0523db76';

describe('describeRelease', () => {
  it('describes a deployed release with its commits and authors', () => {
    const release = ReleaseFixture({
      lastDeploy: DeployFixture({environment: 'control'}),
      commitCount: 4,
      authors: [CommitAuthorFixture()],
    });

    expect(describeRelease(VERSION, release)).toBe(
      "Release '8dbd0523db76' deployed to control: 4 commits by 1 author"
    );
  });

  it('describes a finalized release that was never deployed', () => {
    const release = ReleaseFixture({
      lastDeploy: undefined,
      dateReleased: '2026-11-30T00:00:00Z',
      commitCount: 1,
      authors: [CommitAuthorFixture(), CommitAuthorFixture({email: 'b@example.com'})],
    });

    expect(describeRelease(VERSION, release)).toBe(
      "Release '8dbd0523db76' finalized: 1 commit by 2 authors"
    );
  });

  it('describes a release that was only created', () => {
    const release = ReleaseFixture({lastDeploy: undefined, dateReleased: ''});

    expect(describeRelease(VERSION, release)).toBe("Release '8dbd0523db76' created");
  });

  it('leaves out authors when the commits have none', () => {
    const release = ReleaseFixture({lastDeploy: undefined, commitCount: 5, authors: []});

    expect(describeRelease(VERSION, release)).toBe(
      "Release '8dbd0523db76' created: 5 commits"
    );
  });

  it('falls back to the version without details', () => {
    expect(describeRelease(VERSION)).toBe("Release '8dbd0523db76'");
  });
});
