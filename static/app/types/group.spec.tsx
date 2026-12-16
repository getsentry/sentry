import {getIssueTitleFromType, IssueTitle} from './group';

describe('getIssueTitleFromType', () => {
  it('returns the title when given a known issue type', () => {
    expect(getIssueTitleFromType('error')).toBe(IssueTitle.ERROR);
  });

  it('returns undefined when given an unknown issue type', () => {
    expect(getIssueTitleFromType('not_an_issue_type')).toBeUndefined();
  });

  it('returns undefined when given an inherited object key', () => {
    expect(getIssueTitleFromType('toString')).toBeUndefined();
  });
});
