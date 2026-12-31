declare module 'zxcvbn' {
  interface Result {
    score: 0 | 1 | 2 | 3 | 4;
  }

  function zxcvbn(
    password: string,
    userInputs?: Array<string | number | boolean>
  ): Result;

  export = zxcvbn;
}
