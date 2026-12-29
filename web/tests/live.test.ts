import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { keepLoaded, LIVE_SETTING_EVENT, LIVE_SETTING_KEY, LiveMarks } from "@/lib/live";

const BEAT_MS = 20_000;

class Stream {
  static CLOSED = 2;
  static all: Stream[] = [];
  static get open() {
    return Stream.all.filter((s) => s.readyState !== 2);
  }
  readyState = 1;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(readonly url: string) {
    Stream.all.push(this);
    setInterval(() => this.beats && this.readyState !== 2 && this.named.here?.(), BEAT_MS);
  }
  /** The server says that it is there while there is nothing new. */
  beats = true;
  private named: Record<string, () => void> = {};
  addEventListener(name: string, listener: () => void) {
    this.named[name] = listener;
  }
  close() {
    this.readyState = 2;
  }
  say(marks: object) {
    this.onmessage?.({ data: JSON.stringify(marks) });
  }
  refuse() {
    this.readyState = 2;
    this.onerror?.();
  }
}

let page: EventTarget & { visibilityState: string };
let settings: Record<string, string>;
const asked = vi.fn();
const settle = () => vi.advanceTimersByTimeAsync(0);

function see(visible: boolean) {
  page.visibilityState = visible ? "visible" : "hidden";
  page.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  vi.useFakeTimers();
  Stream.all = [];
  settings = {};
  page = Object.assign(new EventTarget(), { visibilityState: "visible" });
  vi.stubGlobal("document", page);
  vi.stubGlobal("window", Object.assign(new EventTarget(), { localStorage: { getItem: (k: string) => settings[k] ?? null } }));
  vi.stubGlobal("EventSource", Stream);
  asked.mockReset().mockImplementation(async () => Response.json({ tasks: "1", activity: "1" }));
  vi.stubGlobal("fetch", asked);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("what a page shows stays current", () => {
  it("loads at once, and again only when its own topic changed", async () => {
    const load = vi.fn(async () => "1");
    keepLoaded(new LiveMarks(), "tasks", load);
    await settle();
    Stream.all[0].say({ tasks: "1", activity: "1" });
    Stream.all[0].say({ tasks: "1", activity: "2" });
    await vi.advanceTimersByTimeAsync(200_000);
    expect(load).toHaveBeenCalledTimes(1);
    Stream.all[0].say({ tasks: "2", activity: "2" });
    await settle();
    expect(load).toHaveBeenCalledTimes(2);
    expect(asked).not.toHaveBeenCalled();
  });

  it("loads again after a while for what no mark tells, or as often as the page says", async () => {
    const load = vi.fn(async () => "1");
    let freshFor: number | undefined;
    keepLoaded(new LiveMarks(), "tasks", load, () => freshFor);
    await settle();
    Stream.all[0].say({ tasks: "1" });
    await vi.advanceTimersByTimeAsync(299_000);
    expect(load).toHaveBeenCalledTimes(1);
    freshFor = 10_000;
    await vi.advanceTimersByTimeAsync(1_000);
    expect(load).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(load).toHaveBeenCalledTimes(5);
  });

  it.each([
    ["the load says what it stands for", "1"],
    ["the load does not say it", undefined],
  ])("does not miss a change during the first load when %s", async (_, mark) => {
    let version = 1;
    let shown = 0;
    let answer = () => {};
    keepLoaded(new LiveMarks(), "tasks", async () => {
      const read = version;
      await new Promise<void>((resolve) => (answer = resolve));
      shown = read;
      return mark;
    });
    version = 2;
    Stream.all[0].say({ tasks: "2" });
    answer();
    await vi.advanceTimersByTimeAsync(5_000);
    answer();
    await settle();
    expect(shown).toBe(2);
  });

  it("keeps its distance under steady change, and shows the last one", async () => {
    let version = 0;
    let shown = -1;
    const load = vi.fn(async () => {
      shown = version;
      return undefined;
    });
    keepLoaded(new LiveMarks(), "tasks", load);
    for (version = 1; version <= 60; version += 1) {
      Stream.all[0].say({ tasks: String(version) });
      await vi.advanceTimersByTimeAsync(1_000);
    }
    version = 60;
    await vi.advanceTimersByTimeAsync(5_000);
    expect(load.mock.calls.length).toBeLessThanOrEqual(14);
    expect(shown).toBe(60);
  });

  it("loads once more when asked to while it loads", async () => {
    const done: Array<() => void> = [];
    const load = vi.fn(() => new Promise<void>((resolve) => done.push(resolve)));
    const kept = keepLoaded(new LiveMarks(), "tasks", load);
    kept.reload();
    kept.reload();
    expect(load).toHaveBeenCalledTimes(1);
    done[0]();
    await settle();
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("tries a failed load again, more slowly each time, not while hidden, and never once stopped", async () => {
    const load = vi.fn(async () => {
      throw new Error("down");
    });
    const kept = keepLoaded(new LiveMarks(), "tasks", load);
    await vi.advanceTimersByTimeAsync(5_000 + 10_000 + 20_000);
    expect(load).toHaveBeenCalledTimes(4);
    see(false);
    await vi.advanceTimersByTimeAsync(3_600_000);
    expect(load).toHaveBeenCalledTimes(4);
    see(true);
    expect(load).toHaveBeenCalledTimes(5);
    kept.stop();
    await vi.advanceTimersByTimeAsync(600_000);
    expect(load).toHaveBeenCalledTimes(5);
    expect(Stream.open).toHaveLength(0);
  });

  it("aborts the load it is stopped with", () => {
    let signal: AbortSignal | undefined;
    keepLoaded(new LiveMarks(), "tasks", (s) => ((signal = s), new Promise(() => {}))).stop();
    expect(signal?.aborted).toBe(true);
  });
});

describe("a page that lost its marks", () => {
  it("asks for them where the stream fell silent, and keeps a stream that is only quiet", async () => {
    new LiveMarks().listen(() => {});
    const [stream] = Stream.all;
    stream.say({ tasks: "1" });
    await vi.advanceTimersByTimeAsync(200_000);
    expect(asked).not.toHaveBeenCalled();
    stream.beats = false;
    await vi.advanceTimersByTimeAsync(50_000);
    expect(asked).toHaveBeenCalledTimes(1);
    expect(Stream.open).toHaveLength(0);
  });

  it("does not wait forever for a server that takes the question and never answers", async () => {
    asked.mockImplementation(
      (_, { signal }) => new Promise((_, no) => signal.addEventListener("abort", () => no(signal.reason))),
    );
    const live = new LiveMarks();
    live.listen(() => {});
    Stream.all[0].refuse();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(live.lost()).toBe(true);
    expect(asked.mock.calls.length).toBeGreaterThan(1);
  });

  it("knows it after a moment, not while a stream that ended comes back, and forgets it with the next marks", async () => {
    const live = new LiveMarks();
    live.listen(() => {});
    const [stream] = Stream.all;
    stream.say({ tasks: "1" });
    stream.onerror?.();
    await vi.advanceTimersByTimeAsync(5_000);
    stream.say({ tasks: "1" });
    await vi.advanceTimersByTimeAsync(60_000);
    expect(live.lost()).toBe(false);

    stream.onerror?.();
    await vi.advanceTimersByTimeAsync(5_000);
    stream.onerror?.();
    await vi.advanceTimersByTimeAsync(5_000);
    expect(live.lost()).toBe(true);
    stream.say({ tasks: "1" });
    expect(live.lost()).toBe(false);
  });

  it("knows it where the stream is refused and the marks fail, and not while it is hidden", async () => {
    asked.mockImplementation(async () => new Response("", { status: 502 }));
    const live = new LiveMarks();
    live.listen(() => {});
    Stream.all[0].refuse();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(live.lost()).toBe(true);
    see(false);
    expect(live.lost()).toBe(false);
  });

  it("loads soon after they are back, however often it failed", async () => {
    let down = true;
    const load = vi.fn(async () => {
      if (down) throw new Error("down");
    });
    keepLoaded(new LiveMarks(), "tasks", load);
    Stream.all[0].say({ tasks: "1" });
    Stream.all[0].onerror?.();
    await vi.advanceTimersByTimeAsync(200_000);
    const before = load.mock.calls.length;
    down = false;
    Stream.all[0].say({ tasks: "1" });
    await vi.advanceTimersByTimeAsync(5_000);
    expect(load.mock.calls.length).toBeGreaterThan(before);
  });
});

describe("one stream for a page, and none that nobody looks at", () => {
  it("shares one stream and closes it with the last listener", () => {
    const live = new LiveMarks();
    const leave = [live.listen(() => {}), live.listen(() => {})];
    expect(Stream.all).toHaveLength(1);
    leave[0]();
    expect(Stream.open).toHaveLength(1);
    leave[1]();
    leave[1]();
    expect(Stream.open).toHaveLength(0);
  });

  it("rests while hidden or paused, and catches up on return", async () => {
    const load = vi.fn(async () => "1");
    keepLoaded(new LiveMarks(), "tasks", load);
    await settle();
    Stream.all[0].say({ tasks: "1" });
    see(false);
    expect(Stream.open).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(3_600_000);
    expect(asked).not.toHaveBeenCalled();
    see(true);
    Stream.open[0].say({ tasks: "2" });
    await settle();
    expect(load).toHaveBeenCalledTimes(2);

    settings[LIVE_SETTING_KEY] = "0";
    window.dispatchEvent(new Event(LIVE_SETTING_EVENT));
    expect(Stream.open).toHaveLength(0);
  });
});

describe("where no stream gets through", () => {
  it.each([
    ["is refused", async () => Stream.all[0].refuse()],
    ["stays silent", async () => void (await vi.advanceTimersByTimeAsync(8_000))],
  ])("asks for the marks when the stream %s, and tries a stream again later", async (_, fail) => {
    const load = vi.fn(async () => "1");
    keepLoaded(new LiveMarks(), "tasks", load);
    await fail();
    await settle();
    expect(Stream.open).toHaveLength(0);
    expect(asked).toHaveBeenCalledTimes(1);
    asked.mockImplementation(async () => Response.json({ tasks: "2" }));
    await vi.advanceTimersByTimeAsync(15_000);
    expect(load).toHaveBeenCalledTimes(2);
    expect(Stream.all).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(300_000);
    expect(Stream.all).toHaveLength(2);
  });

  it("stays current by loading each minute with an API that knows no marks, and asks it no more than twice a minute", async () => {
    asked.mockImplementation(async () => new Response("", { status: 404 }));
    const load = vi.fn(async () => undefined);
    keepLoaded(new LiveMarks(), "tasks", load);
    Stream.all[0].refuse();
    await vi.advanceTimersByTimeAsync(240_000);
    expect(load).toHaveBeenCalledTimes(5);
    expect(asked.mock.calls.length).toBeLessThanOrEqual(10);
  });
});
