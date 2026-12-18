import {getPullRequestFilesBaseUrl} from './pullRequestFiles';

describe('getPullRequestFilesBaseUrl', () => {
  it.each([
    ['https://github.com/org/repo/pull/42', 'https://github.com/org/repo/blob/abc123'],
    [
      'https://gitlab.com/org/repo/-/merge_requests/42',
      'https://gitlab.com/org/repo/-/blob/abc123',
    ],
    [
      'https://bitbucket.org/org/repo/pull-requests/42',
      'https://bitbucket.org/org/repo/src/abc123',
    ],
  ])('points %s at the files of the head commit', (pullRequestUrl, baseUrl) => {
    expect(getPullRequestFilesBaseUrl(pullRequestUrl, 'abc123')).toBe(baseUrl);
  });

  it.each([
    [null, 'abc123'],
    ['not a url', 'abc123'],
    ['https://github.com/org/repo/pull/42', null],
  ])('returns nothing for the URL %s and head commit %s', (pullRequestUrl, headSha) => {
    expect(getPullRequestFilesBaseUrl(pullRequestUrl, headSha)).toBeUndefined();
  });
});
