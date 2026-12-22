/* Simple event bus used by UI components to react to plan changes,
 * transport updates, and job status without tight coupling. */
type BusEvent = { type: string; [key: string]: any };

const handlers: Map<string, Array<(e: any) => void>> = new Map();

export const bus = {
  on(type: string, fn: (e: any) => void) {
    if (!handlers.has(type)) handlers.set(type, []);
    handlers.get(type)!.push(fn);
    return () => {
      const hs = handlers.get(type);
      if (hs) hs.splice(hs.indexOf(fn), 1);
    };
  },
  off(type: string, fn: (e: any) => void) {
    const hs = handlers.get(type);
    if (hs) hs.splice(hs.indexOf(fn), 1);
  },
  emit(type: string, data: any) {
    const hs = handlers.get(type);
    if (hs) hs.forEach((fn) => fn(data));
  },
};
