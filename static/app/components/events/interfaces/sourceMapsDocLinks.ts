export const projectPlatformToDocsMap: Record<string, string> = {
  'node-azurefunctions': 'azure-functions',
  'node-cloudflare-pages': 'cloudflare',
  'node-cloudflare-workers': 'cloudflare',
  'node-connect': 'connect',
  'node-express': 'express',
  'node-fastify': 'fastify',
  'node-gcpfunctions': 'gcp-functions',
  'node-hapi': 'hapi',
  'node-hono': 'hono',
  'node-koa': 'koa',
  'node-nestjs': 'nestjs',
  'node-restify': 'restify',
  'node-awslambda': 'aws-lambda',
  'javascript-react': 'react',
  'javascript-angular': 'angular',
  'javascript-ember': 'ember',
  'javascript-gatsby': 'gatsby',
  'javascript-vue': 'vue',
  'javascript-nextjs': 'nextjs',
  'javascript-nuxt': 'nuxt',
  'javascript-remix': 'remix',
  'javascript-solid': 'solid',
  'javascript-solidstart': 'solidstart',
  'javascript-svelte': 'svelte',
  'javascript-sveltekit': 'sveltekit',
  'javascript-astro': 'astro',
  'javascript-tanstackstart-react': 'tanstackstart-react',
  'react-native': 'react-native',
  expo: 'react-native',
};

export function getSourceMapsDocLinks(platform: string) {
  if (platform === 'react-native') {
    return {
      sourcemaps: 'https://docs.sentry.io/platforms/react-native/sourcemaps/',
      legacyUploadingMethods:
        'https://docs.sentry.io/platforms/react-native/sourcemaps/troubleshooting/legacy-uploading-methods/',
      sentryCli: 'https://docs.sentry.io/platforms/react-native/sourcemaps/uploading/',
      bundlerPluginRepoLink:
        'https://docs.sentry.io/platforms/react-native/manual-setup/metro/',
      debugIds: 'https://docs.sentry.io/platforms/react-native/sourcemaps/debug-ids/',
    };
  }

  const basePlatformUrl =
    platform === 'javascript'
      ? 'https://docs.sentry.io/platforms/javascript'
      : `https://docs.sentry.io/platforms/javascript/guides/${platform}`;

  return {
    sourcemaps: `${basePlatformUrl}/sourcemaps/`,
    // Although we have a few specific sourcemap pages (see: https://github.com/getsentry/sentry-docs/tree/master/platform-includes/sourcemaps/primer),
    // they don't include the Sentry bundler section. All the others just render content for JavaScript.
    // Therefore, we have a static link here.
    sentryBundleSupport:
      'https://docs.sentry.io/platforms/javascript/sourcemaps/#sentry-bundler-support',
    // cordova and capacitor are not supported. (see: https://github.com/getsentry/sentry-docs/blob/c64fb081cad715dc9dd7639265e09c372c3a65e3/docs/platforms/javascript/common/sourcemaps/troubleshooting_js/artifact-bundles.mdx?plain=1#L4-L6)
    debugIds: ['cordova', 'capacitor'].includes(platform)
      ? undefined
      : `${basePlatformUrl}/sourcemaps/troubleshooting_js/debug-ids/`,
    // cordova and capacitor are not supported. (see: https://github.com/getsentry/sentry-docs/blob/c64fb081cad715dc9dd7639265e09c372c3a65e3/docs/platforms/javascript/common/sourcemaps/troubleshooting_js/artifact-bundles.mdx?plain=1#L4-L6)
    legacyUploadingMethods: ['cordova', 'capacitor'].includes(platform)
      ? undefined
      : `${basePlatformUrl}/sourcemaps/troubleshooting_js/legacy-uploading-methods/`,
    rewriteFrames: `${basePlatformUrl}/configuration/integrations/rewriteframes/`,
    // nextjs, remix, solidstart, sveltekit, astro and nuxt are not supported. (see: https://github.com/getsentry/sentry-docs/blob/c341c7679d84bc0fdb05335ebe150c2ca6469e1d/docs/platforms/javascript/common/sourcemaps/uploading/index.mdx?plain=1#L5-L11)
    sentryCli: ['nextjs', 'remix', 'solidstart', 'sveltekit', 'astro', 'nuxt'].includes(
      platform
    )
      ? undefined
      : `${basePlatformUrl}/sourcemaps/uploading/cli/`,
    // a few platforms are not supported. (see: https://github.com/getsentry/sentry-docs/blob/db4ea29ed330b69bf95b526c7dd988a1dda5e542/docs/platforms/javascript/common/sourcemaps/uploading/hosting-publicly.mdx?plain=1#L5-L22)
    hostingPublicly: [
      'node',
      'aws-lambda',
      'azure-functions',
      'connect',
      'express',
      'fastify',
      'gcp-functions',
      'hapi',
      'hono',
      'koa',
      'nestjs',
      'nextjs',
      'astro',
      'nuxt',
      'remix',
      'solidstart',
      'sveltekit',
    ].includes(platform)
      ? undefined
      : `${basePlatformUrl}/sourcemaps/uploading/hosting-publicly/`,
    bundlerPluginRepoLink:
      'https://github.com/getsentry/sentry-javascript-bundler-plugins',
  };
}
