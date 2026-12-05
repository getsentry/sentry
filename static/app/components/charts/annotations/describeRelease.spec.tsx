import {DeployFixture} from 'sentry-fixture/deploy';
import {ReleaseFixture} from 'sentry-fixture/release';

import {describeRelease} from './describeRelease';

const VERSION = 'frontend@8dbd0523db76';

describe('describeRelease', () => {
  it('says where a deployed release went', () => {
    const release = ReleaseFixture({lastDeploy: DeployFixture({environment: 'control'})});

    expect(describeRelease(VERSION, release)).toEqual({
      title: 'Release 8dbd0523db76',
      description: 'Deployed to control',
    });
  });

  it('has no description for a release that was never deployed', () => {
    const release = ReleaseFixture({lastDeploy: undefined});

    expect(describeRelease(VERSION, release)).toEqual({
      title: 'Release 8dbd0523db76',
      description: undefined,
    });
  });
});
