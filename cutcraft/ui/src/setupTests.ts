import { setActivePinia, createPinia } from 'pinia';
setActivePinia(createPinia());

// Mock fetch for relative API URLs in jsdom (no real backend in tests)
const originalFetch = globalThis.fetch;
globalThis.fetch = async (input: any, init?: any) => {
  const url = typeof input === 'string' ? input : input.url;
  if (typeof url === 'string' && url.startsWith('/api/')) {
    return new Response(JSON.stringify({}), { status: 200, headers: { 'content-type': 'application/json' } });
  }
  return originalFetch(input, init);
};
