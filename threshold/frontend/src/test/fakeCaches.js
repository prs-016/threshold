// In-memory CacheStorage for service worker tests (node has Request/Response but no caches).

function keyOf(input, ignoreSearch = false) {
  const url = new URL(typeof input === "string" ? input : input.url, "http://app.test");
  if (ignoreSearch) url.search = "";
  url.hash = "";
  return url.toString();
}

export class FakeCache {
  constructor() {
    this.entries = new Map();
  }
  async match(input, { ignoreSearch = false } = {}) {
    if (ignoreSearch) {
      const wanted = keyOf(input, true);
      for (const [k, res] of this.entries) if (keyOf(k, true) === wanted) return res.clone();
      return undefined;
    }
    const res = this.entries.get(keyOf(input));
    return res ? res.clone() : undefined;
  }
  async put(input, response) {
    this.entries.set(keyOf(input), response.clone());
  }
  async add(input) {
    this.entries.set(keyOf(input), new Response(`precached ${keyOf(input)}`, { status: 200 }));
  }
  async addAll(list) {
    for (const item of list) await this.add(item);
  }
  async delete(input) {
    return this.entries.delete(keyOf(input));
  }
  async keys() {
    return [...this.entries.keys()].map((k) => new Request(k));
  }
}

export class FakeCacheStorage {
  constructor() {
    this.stores = new Map();
  }
  async open(name) {
    if (!this.stores.has(name)) this.stores.set(name, new FakeCache());
    return this.stores.get(name);
  }
  async keys() {
    return [...this.stores.keys()];
  }
  async delete(name) {
    return this.stores.delete(name);
  }
  async has(name) {
    return this.stores.has(name);
  }
}
