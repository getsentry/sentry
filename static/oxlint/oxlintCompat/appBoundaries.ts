import boundaries from '@boundaries/eslint-plugin';

// Give each incubating policy its own suppression budget. An existing app
// import must never suppress a violation of the permanent dependency rules.
const appBoundaries = {
  meta: {name: 'app-boundaries'},
  rules: {
    'no-components': boundaries.rules.dependencies,
    'no-views': boundaries.rules.dependencies,
  },
};

export default appBoundaries;
