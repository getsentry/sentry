// Rstest passes variable imports to Node, which can't import a directory.
// Use Rspack's context to load the same platform index modules as the app.
/** @param {string} source */
module.exports = function docsLoader(source) {
  return source.replace(
    /import\(\s*(?:\/\*.*?\*\/\s*)?`sentry\/gettingStartedDocs\/\$\{platform\.id\}`\s*\)/,
    "import.meta.webpackContext('sentry/gettingStartedDocs', {regExp: /^\\.\\/[^/]+\\/index\\.tsx$/})('./' + platform.id + '/index.tsx')"
  );
};
