import {signupDataSchema, signupFormOptions} from './signupFormOptions';

const signup = {
  ...signupFormOptions.defaultValues,
  name: 'Jane Doe',
  organizationName: 'Example',
  email: 'jane@example.com',
  password: 'a-secure-password',
  dataStorageLocation: 'de',
  iAgree: true,
};

it.each([
  ['name', 'a'.repeat(31)],
  ['name', '<b>Jane</b>'],
  ['organizationName', 'a'.repeat(65)],
  ['organizationName', 'https://example.com'],
  ['password', 'short'],
  ['password', 'a'.repeat(257)],
  ['password', '12345678'],
  ['promoCode', 'a'.repeat(65)],
  ['dataStorageLocation', 'abc'],
])('rejects an invalid %s before submission', (field, value) => {
  const result = signupDataSchema.safeParse({...signup, [field]: value});

  expect(result.error?.issues.map(issue => issue.path)).toEqual([[field]]);
});

it('counts Unicode code points and preserves password whitespace', () => {
  const password = ` ${'🌱'.repeat(254)} `;
  const result = signupDataSchema.parse({
    ...signup,
    name: '🌱'.repeat(30),
    organizationName: '🌱'.repeat(64),
    promoCode: '🌱'.repeat(64),
    password,
  });

  expect(result.password).toBe(password);
});
