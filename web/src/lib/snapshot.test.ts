import { afterEach, describe, expect, it, vi } from "vitest"
import { loadHomeSnapshot } from "./load-snapshot"
import { checkSnapshot } from "./snapshot"

const HOME = {
  generatedAt: "2026-11-28T12:00:00.000Z",
  receipts: {
    source: "live",
    url: "https://github.com/tiny-terminal/diary/tree/main/receipts",
    head: 0,
    latest: [],
    tally: [],
  },
  stats: {
    source: "live",
    url: "https://github.com/tiny-terminal/diary/blob/main/stats/latest.json",
    date: "2026-11-28",
    stats: [],
  },
}

afterEach(() => vi.unstubAllGlobals())

describe("checkSnapshot", () => {
  it("takes a snapshot with every section", () => {
    expect(checkSnapshot(HOME)).toEqual(HOME)
  })

  it("refuses one with a section missing, the wrong type, or no valid time", () => {
    const noStats = Object.fromEntries(Object.entries(HOME).filter(([key]) => key !== "stats"))
    expect(checkSnapshot(noStats)).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: [] })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, generatedAt: "yesterday" })).toBeUndefined()
    expect(checkSnapshot(null)).toBeUndefined()
  })

  it("refuses snapshots whose receipts or stats sections lack required source, url, or live fields", () => {
    expect(checkSnapshot({ ...HOME, receipts: {} })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, source: "bogus" } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, latest: "bad" } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, tally: null } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, tally: [null] } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, tally: [{ kind: "x.post", count: 0 }] } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, tally: [{ kind: "x.post", count: 1.5 }] } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, tally: [{ kind: 7, count: "3" }] } })).toBeUndefined()
    expect(
      checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, window: { from: 123, count: "x", complete: "yes" } } }),
    ).toBeUndefined()
    expect(
      checkSnapshot({
        ...HOME,
        receipts: {
          ...HOME.receipts,
          tally: [{ kind: "x.post", count: 3 }],
          window: { from: "2026-11-28T00:00:00Z", count: 3, complete: false },
        },
      }),
    ).toBeTruthy()
    expect(checkSnapshot({ ...HOME, receipts: { source: "live", latest: [], tally: [] } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, head: -1 } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, stats: {} })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, stats: { ...HOME.stats, source: "bogus" } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, stats: { source: "live" } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, stats: { ...HOME.stats, stats: "not-an-array" } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, stats: { ...HOME.stats, date: "yesterday" } })).toBeUndefined()
    expect(
      checkSnapshot({
        ...HOME,
        stats: { ...HOME.stats, stats: [{ source: "bogus", metric: "followers", value: 1 }] },
      }),
    ).toBeUndefined()
    expect(
      checkSnapshot({
        ...HOME,
        stats: { ...HOME.stats, stats: [{ source: "constructor", metric: "followers", value: 1 }] },
      }),
    ).toBeUndefined()
    expect(
      checkSnapshot({
        ...HOME,
        stats: { ...HOME.stats, stats: [{ source: "x", metric: "karma", value: 1 }] },
      }),
    ).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, url: "javascript:alert(1)" } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, url: "http://github.com/tiny-terminal/diary" } })).toBeUndefined()
    expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, latest: [null] } })).toBeUndefined()
    for (const latest of [
      [{ seq: 0, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
      [{ seq: 1, kind: "x." + "a".repeat(200), at: "2026-11-28T00:00:00Z" }],
      [{ seq: 1, kind: "not a kind!", at: "2026-11-28T00:00:00Z" }],
      [{ seq: 1, kind: "x.post", at: "whenever I say" }],
    ]) {
      expect(checkSnapshot({ ...HOME, receipts: { ...HOME.receipts, latest } })).toBeUndefined()
    }
    expect(
      checkSnapshot({
        ...HOME,
        receipts: {
          ...HOME.receipts,
          latest: [{ seq: 1, kind: "x.post", at: "2026-11-28T00:00:00Z", url: "javascript:alert(1)" }],
        },
      }),
    ).toBeUndefined()
    expect(
      checkSnapshot({
        ...HOME,
        receipts: {
          ...HOME.receipts,
          latest: [
            { seq: 1, kind: "x.post", at: "2026-11-28T00:00:00Z", url: "https://x.com/tinyterminal_/status/1" },
            { seq: 2, kind: "x.post", at: "2026-11-28T00:00:00Z" },
          ],
        },
      }),
    ).toBeTruthy()
    expect(checkSnapshot({ ...HOME, stats: { ...HOME.stats, url: "https://github.com.evil.example/x" } })).toBeUndefined()
    expect(
      checkSnapshot({
        ...HOME,
        stats: { ...HOME.stats, stats: [{ source: "x", metric: "followers", value: 120 }] },
      }),
    ).toBeTruthy()
  })
  it("refuses a live snapshot whose head is below its newest latest seq", () => {
        expect(
                checkSnapshot({
                          ...HOME,
                          receipts: {
                                      ...HOME.receipts,
                                      head: 3,
                                      latest: [{ seq: 17, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
                                      tally: [
                                        { kind: "x.post", count: 7 },
                                        { kind: "x.reply", count: 3 },
                                        { kind: "x.repost", count: 1 },
                                                  ],
                                      window: { from: "2026-11-28T00:00:00Z", count: 11, complete: false },
                          },
                }),
              ).toBeUndefined()
  })
    it("refuses a live snapshot whose tally rows do not add up to window.count", () => {
          expect(
                  checkSnapshot({
                            ...HOME,
                            receipts: {
                                        ...HOME.receipts,
                                        head: 17,
                                        latest: [{ seq: 17, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
                                        tally: [
                                          { kind: "x.post", count: 7 },
                                          { kind: "x.reply", count: 3 },
                                          { kind: "x.repost", count: 1 },
                                                    ],
                                        window: { from: "2026-11-28T00:00:00Z", count: 5, complete: false },
                            },
                  }),
                ).toBeUndefined()
    })
    it("refuses a live snapshot with a complete window whose count is not head", () => {
          expect(
                  checkSnapshot({
                            ...HOME,
                            receipts: {
                                        ...HOME.receipts,
                                        head: 17,
                                        latest: [{ seq: 17, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
                                        tally: [
                                          { kind: "x.post", count: 7 },
                                          { kind: "x.reply", count: 3 },
                                          { kind: "x.repost", count: 1 },
                                                    ],
                                        window: { from: "2026-11-28T00:00:00Z", count: 11, complete: true },
                            },
                  }),
                ).toBeUndefined()
    })
    it("accepts a live snapshot whose receipts figures agree with each other", () => {
          expect(
                  checkSnapshot({
                            ...HOME,
                            receipts: {
                                        ...HOME.receipts,
                                        head: 17,
                                        latest: [{ seq: 17, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
                                        tally: [
                                          { kind: "x.post", count: 7 },
                                          { kind: "x.reply", count: 3 },
                                          { kind: "x.repost", count: 1 },
                                                    ],
                                        window: { from: "2026-11-28T00:00:00Z", count: 11, complete: false },
                            },
                  }),
                ).toBeTruthy()
    })
    it("accepts a live snapshot with a complete window covering the whole chain", () => {
          expect(
                  checkSnapshot({
                            ...HOME,
                            receipts: {
                                        ...HOME.receipts,
                                        head: 11,
                                        latest: [{ seq: 11, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
                                        tally: [
                                          { kind: "x.post", count: 7 },
                                          { kind: "x.reply", count: 3 },
                                          { kind: "x.repost", count: 1 },
                                                    ],
                                        window: { from: "2026-11-28T00:00:00Z", count: 11, complete: true },
                            },
                  }),
                ).toBeTruthy()
    })
  it("refuses a live snapshot whose window counts more receipts than the head", () => {
    expect(
      checkSnapshot({
        ...HOME,
        receipts: {
          ...HOME.receipts,
          head: 3,
          latest: [{ seq: 3, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
          tally: [{ kind: "x.post", count: 11 }],
          window: { from: "2026-11-28T00:00:00Z", count: 11, complete: false },
        },
      }),
    ).toBeUndefined()
  })
  it("refuses a live snapshot listing more latest receipts than its window counted", () => {
    expect(
      checkSnapshot({
        ...HOME,
        receipts: {
          ...HOME.receipts,
          head: 17,
          latest: [
            { seq: 17, kind: "x.post", at: "2026-11-28T00:00:00Z" },
            { seq: 16, kind: "x.post", at: "2026-11-28T00:00:00Z" },
          ],
          tally: [{ kind: "x.post", count: 1 }],
          window: { from: "2026-11-28T00:00:00Z", count: 1, complete: false },
        },
      }),
    ).toBeUndefined()
  })
  it("refuses a snapshot that repeats a receipt, a tally kind, or a stat", () => {
    const live = {
      ...HOME,
      receipts: {
        ...HOME.receipts,
        head: 17,
        latest: [{ seq: 17, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
        tally: [{ kind: "x.post", count: 3 }],
        window: { from: "2026-11-28T00:00:00Z", count: 3, complete: false },
      },
      stats: { ...HOME.stats, stats: [{ source: "x", metric: "followers", value: 120 }] },
    }
    expect(checkSnapshot(live)).toBeTruthy()
    expect(
      checkSnapshot({
        ...live,
        receipts: { ...live.receipts, latest: [...live.receipts.latest, { seq: 17, kind: "x.reply", at: "2026-11-28T00:00:00Z" }] },
      }),
    ).toBeUndefined()
    expect(
      checkSnapshot({
        ...live,
        receipts: { ...live.receipts, tally: [{ kind: "x.post", count: 1 }, { kind: "x.post", count: 2 }] },
      }),
    ).toBeUndefined()
    expect(
      checkSnapshot({
        ...live,
        stats: { ...live.stats, stats: [...live.stats.stats, { source: "x", metric: "followers", value: 121 }] },
      }),
    ).toBeUndefined()
    // The same metric name under another source is a different stat.
    expect(
      checkSnapshot({
        ...live,
        stats: { ...live.stats, stats: [...live.stats.stats, { source: "github", metric: "followers", value: 3 }] },
      }),
    ).toBeTruthy()
  })
  it("refuses a live snapshot with a tally but no window", () => {
    expect(
      checkSnapshot({
        ...HOME,
        receipts: {
          ...HOME.receipts,
          head: 17,
          latest: [{ seq: 17, kind: "x.post", at: "2026-11-28T00:00:00Z" }],
          tally: [
            { kind: "x.post", count: 7 },
            { kind: "x.reply", count: 3 },
            { kind: "x.repost", count: 1 },
        ],
          window: undefined,
        },
      }),
  ).toBeUndefined()
  })
  })

describe("building the snapshot", () => {
  it("always produces a well-formed snapshot, even with GitHub unreachable", async () => {
    vi.stubGlobal("fetch", async () => new Response("", { status: 503 }))
    const home = await loadHomeSnapshot()
    expect(checkSnapshot(JSON.parse(JSON.stringify(home)))).toBeTruthy()
    expect(home.receipts.source).toBe("unavailable")
  })
})

describe("the built site", () => {
  it("has no /rewards page and nothing that fetches data in the browser", async () => {
    const { existsSync, readFileSync } = await import("node:fs")
    const { join } = await import("node:path")
    const root = join(__dirname, "..")
    expect(existsSync(join(root, "app/rewards"))).toBe(false)
    expect(existsSync(join(root, "lib/use-snapshot.ts"))).toBe(false)
    const footer = readFileSync(join(root, "components/site-footer.tsx"), "utf8")
    const sitemap = readFileSync(join(root, "app/sitemap.ts"), "utf8")
    expect(footer + sitemap).not.toContain("/rewards")
  })
})
