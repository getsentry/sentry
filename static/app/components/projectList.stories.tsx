import {Fragment} from 'react';

import * as Storybook from 'sentry/stories';

import {ProjectList} from './projectList';

const PROJECT_SLUGS = ['sentry', 'javascript', 'snuba', 'seer'];

export default Storybook.story('ProjectList', story => {
  story('Configuring the number of visible projects', () => (
    <Fragment>
      <p>
        The number of visible projects is configurable with the{' '}
        <Storybook.JSXProperty name="maxVisibleProjects" value /> prop.
      </p>
      <p>The default is 2.</p>
      <Storybook.PropMatrix
        propMatrix={{maxVisibleProjects: [1, 2, 3, 4]}}
        render={props => <ProjectList {...props} projectSlugs={PROJECT_SLUGS} />}
        selectedProps={['maxVisibleProjects']}
      />
    </Fragment>
  ));
});
