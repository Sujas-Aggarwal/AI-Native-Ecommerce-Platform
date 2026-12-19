import { invokeTool, request } from './api';
import { readTab, removeTab, writeTab } from './tabState';

const RESULT_PAGES = 'shop-result-pages';
let resultPages = readTab(RESULT_PAGES, []);

export function resultPagePath(path, result) {
  const url = new URL(path, window.location.origin);
  url.searchParams.set('results', crypto.randomUUID());
  const href = url.pathname + url.search;
  resultPages = [...resultPages.slice(-7), { href, result }];
  writeTab(RESULT_PAGES, resultPages);
  return href;
}

function pageResult(request) {
  const url = new URL(request.url);
  const href = url.pathname + url.search;
  return url.searchParams.has('results') ? resultPages.find((entry) => entry.href === href)?.result : undefined;
}

export function clearResultPages() {
  resultPages = [];
  removeTab(RESULT_PAGES);
}

export const FRAME_FILTERS = {
  frame_color: null, frame_thickness: null, frame_shape: null, exclude_frame_shape: null,
  frame_transparency: null, frame_construction: null,
};

function frameFilters(params) {
  const choices = {
    frame_thickness: ['Thin', 'Medium', 'Thick', 'Oversized'],
    frame_transparency: ['Transparent', 'Semi-Transparent', 'Opaque'],
    frame_construction: ['Full Rim', 'Half Rim', 'Rimless'],
  };
  return Object.fromEntries(Object.keys(FRAME_FILTERS).map((key) => {
    const value = params.get(key)?.trim().slice(0, 30) || null;
    return [key, !choices[key] || choices[key].includes(value) ? value : null];
  }));
}

export const BASE_SEARCH = {
  ...FRAME_FILTERS,
  query: '', category: 'all', availability: 'all', sort: 'featured', mode: 'keyword', max_credits: null, offset: 0, limit: 12,
};
export const AVAILABILITY_OPTIONS = [
  ['all', 'Any availability'], ['in_stock', 'In stock only'],
  ['out_of_stock', 'Out of stock'], ['restocking', 'Restock expected'],
];

function availability(value) {
  return AVAILABILITY_OPTIONS.some(([option]) => option === value) ? value : 'all';
}

export const CATEGORIES = [['all', 'All frames'], ['eyeglasses', 'Eyeglasses'], ['sunglasses', 'Sunglasses']];

function integer(value, min, max, fallback) {
  if (!/^\d+$/.test(value || '')) return fallback;
  const number = Number(value);
  return number >= min && number <= max ? number : fallback;
}

export function shopPath(options = {}) {
  const filters = { ...BASE_SEARCH, ...options };
  const params = new URLSearchParams();
  for (const [field, value] of Object.entries(filters)) {
    if (field in BASE_SEARCH && value != null && value !== BASE_SEARCH[field]) params.set(field, value);
  }
  return params.size ? `/shop?${params}` : '/shop';
}

export function recommendationsPath(options = {}) {
  const params = new URLSearchParams();
  const defaults = { category: 'all', availability: 'in_stock', limit: 8, max_credits: null, ...FRAME_FILTERS };
  for (const [field, value] of Object.entries(defaults)) {
    if (options[field] != null && options[field] !== value) params.set(field, options[field]);
  }
  return params.size ? `/for-you?${params}` : '/for-you';
}

export function loadRecommendations({ request: route }) {
  const result = pageResult(route);
  if (result) return result;
  const p = new URL(route.url).searchParams;
  const category = p.get('category');
  const filters = {
    ...frameFilters(p),
    category: CATEGORIES.some(([value]) => value === category) ? category : 'all',
    availability: availability(p.get('availability') || 'in_stock'),
    max_credits: integer(p.get('max_credits'), 1, 10000, null),
    limit: integer(p.get('limit'), 1, 12, 8),
  };
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value != null));
  return request(`/api/recommendations?${query}`, { signal: route.signal });
}

export function comparePath(skus) {
  const params = new URLSearchParams(skus.map((sku) => ['sku', sku]));
  return params.size ? `/compare?${params}` : '/compare';
}

export function similarPath(sku, options = {}) {
  const { max_credits: maxCredits, limit = 6, include_variants: variants } = options;
  const params = new URLSearchParams();
  if (maxCredits) params.set('max_credits', maxCredits);
  if (limit !== 6) params.set('limit', limit);
  if (variants) params.set('include_variants', 'true');
  if (options.availability && options.availability !== 'all') params.set('availability', options.availability);
  for (const field of Object.keys(FRAME_FILTERS)) {
    if (options[field]) params.set(field, options[field]);
  }
  return `/products/${sku}/similar${params.size ? `?${params}` : ''}`;
}

function readFilters(url) {
  const p = new URL(url).searchParams;
  const category = p.get('category');
  const sort = p.get('sort');
  return {
    ...frameFilters(p),
    availability: availability(p.get('availability')),
    query: (p.get('query') || '').slice(0, 100),
    category: CATEGORIES.some(([value]) => value === category) ? category : BASE_SEARCH.category,
    mode: p.get('mode') === 'semantic' ? 'semantic' : BASE_SEARCH.mode,
    sort: ['price_asc', 'price_desc'].includes(sort) ? sort : BASE_SEARCH.sort,
    max_credits: integer(p.get('max_credits'), 1, 10000, null),
    offset: integer(p.get('offset'), 0, 10000, 0),
    limit: integer(p.get('limit'), 1, 48, BASE_SEARCH.limit),
  };
}

export async function loadCatalog({ request: route }) {
  const filters = readFilters(route.url);
  const listing = pageResult(route);
  if (listing) return { filters, listing };
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value != null));
  return { filters, listing: await request(`/api/products?${query}`, { signal: route.signal }) };
}

function loadProductPath(params) {
  const sku = integer(params.sku, 1, 2147483647, null);
  if (sku == null) throw new Response('Frame not found.', { status: 404 });
  return `/api/products/${sku}`;
}

export function loadProduct({ request: route, params }) {
  return request(loadProductPath(params), { signal: route.signal });
}

export function loadSimilar({ request: route, params }) {
  const result = pageResult(route);
  if (result) return result;
  const p = new URL(route.url).searchParams;
  const query = new URLSearchParams();
  const max = integer(p.get('max_credits'), 1, 10000, null);
  const limit = integer(p.get('limit'), 1, 12, 6);
  if (max != null) query.set('max_credits', max);
  query.set('limit', limit);
  if (p.get('include_variants') === 'true') query.set('include_variants', 'true');
  query.set('availability', availability(p.get('availability')));
  for (const [field, value] of Object.entries(frameFilters(p))) {
    if (value != null) query.set(field, value);
  }
  return request(`${loadProductPath(params)}/similar?${query}`, { signal: route.signal });
}

export function tryOnPath(skus = []) {
  const query = new URLSearchParams(skus.map((sku) => ['sku', sku]));
  return query.size ? `/try-on?${query}` : '/try-on';
}

export async function loadTryOn({ request: route }) {
  const { signal } = route;
  const { skus } = await request('/api/try-on/frames', { signal });
  const requested = [...new Set(new URL(route.url).searchParams.getAll('sku')
    .map((sku) => integer(sku, 1, 2147483647, null)).filter(Boolean))].slice(0, 4);
  const selected = requested.length ? requested : skus;
  try {
    const result = await invokeTool('try_on_frames', { skus: selected }, { signal });
    return { result, selected, skus };
  } catch (error) {
    if (error.status === 401) return { result: null, selected, skus };
    throw error;
  }
}

export function loadComparison({ request: route }) {
  const result = pageResult(route);
  if (result) return result;
  const skus = [...new Set(new URL(route.url).searchParams.getAll('sku')
    .map((sku) => integer(sku, 1, 2147483647, null)).filter(Boolean))].slice(0, 4);
  if (skus.length < 2) return { items: [] };
  return request('/api/compare', { method: 'POST', body: { skus }, signal: route.signal });
}

export function privateLoader(path) {
  return async ({ request: route, params }) => {
    try {
      return await request(typeof path === 'function' ? path(params) : path, { signal: route.signal });
    } catch (error) {
      if (error.status === 401) return null;
      if (error.status === 409 && path === '/api/checkout') return { empty: true };
      throw error;
    }
  };
}

export async function loadAccount(route) {
  const [history, profile] = await Promise.all([
    privateLoader('/api/orders')(route), privateLoader('/api/profile')(route),
  ]);
  return { orders: history?.orders ?? [], profile };
}

export async function loadStore({ request: route }) {
  const { signal } = route;
  const [account, manifest] = await Promise.all([request('/api/me', { signal }), request('/api/tools', { signal })]);
  const [cart, wallet] = account.user
    ? await Promise.all([request('/api/cart', { signal }), request('/api/wallet', { signal })])
    : [null, null];
  return { user: account.user, tools: manifest.tools, cart, wallet };
}
