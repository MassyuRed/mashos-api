// Minimal transaction/lock transport for Node. Web Crypto is real.
export function storageMock() {
  let value, tail = Promise.resolve();
  const run = (_name, fn) => {
    const result = tail.then(fn);
    tail = result.catch(() => {});
    return result;
  };
  const indexedDB = {
    open() {
      const request = {};
      request.result = {close() {}, transaction() {
        const tx = {objectStore() {
          return {
            get: () => ({result: structuredClone(value)}),
            put: data => { value = structuredClone(data); return {}; },
            delete: () => { value = undefined; return {}; },
          };
        }};
        queueMicrotask(() => tx.oncomplete());
        return tx;
      }};
      queueMicrotask(() => request.onsuccess());
      return request;
    },
    snapshot: () => value,
  };
  return { indexedDB, navigator: {locks:{request:run}}, TextEncoder, TextDecoder };
}
