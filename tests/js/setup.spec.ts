describe('setImmediate', () => {
  it('passes every extra argument to the callback when called with arguments', async () => {
    const received = await new Promise<unknown[]>(resolve => {
      setImmediate((...args: unknown[]) => resolve(args), 'first', 'second');
    });

    expect(received).toEqual(['first', 'second']);
  });

  it('runs the callback before a pending timer when the first argument is numeric', async () => {
    const order: string[] = [];

    await new Promise<void>(resolve => {
      setImmediate(value => order.push(`immediate ${value}`), 500);
      setTimeout(() => {
        order.push('timer');
        resolve();
      }, 100);
    });

    expect(order).toEqual(['immediate 500', 'timer']);
  });
});
