"use client";

import { useCallback, useEffect, useRef } from "react";

/** What the API can tell a change of (api/app/services/live_marks_service.py). */
export type LiveTopic = "tasks" | "activity";
type Marks = Partial<Record<LiveTopic, string>>;

/**
 * Reads what a page shows of one topic. It may answer the mark its data stands for.
 * A load that throws is tried again; one whose signal is aborted has been replaced.
 */
export type LiveLoad = (signal: AbortSignal) => Promise<string | null | undefined | void>;

export const LIVE_SETTING_KEY = "coherence_live_updates_enabled";
export const LIVE_SETTING_EVENT = "coherence:live-updates-setting";

const TOPICS = "topics=tasks,activity";
const FIRST_WORD_MS = 8_000;
const ASK_EVERY_MS = 15_000;
const ASK_AT_MOST_EVERY_MS = 120_000;
const STREAM_AGAIN_MS = 300_000;
const RETRY_MS = 5_000;
const RETRY_AT_MOST_MS = 60_000;
/** However fast the marks change, a page starts its loads at least this far apart. */
const LOAD_GAP_MS = 5_000;
/** What no mark tells is still seen after this long, and sooner where there are no marks at all. */
const FRESH_FOR_MS = 300_000;
const FRESH_WITHOUT_MARKS_MS = 60_000;

/**
 * The marks of the topics, for everyone on this page. It listens to one stream while
 * someone wants to know and the page is seen, and asks now and then where no stream gets through.
 */
export class LiveMarks {
  private listeners = new Set<(marks: Marks) => void>();
  private marks: Marks | null = null;
  private stream: EventSource | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private asking: AbortController | null = null;
  private streamAgainAt = 0;
  private failures = 0;

  constructor(private readonly base = "/api/live") {}

  listen(listener: (marks: Marks) => void): () => void {
    this.listeners.add(listener);
    if (this.listeners.size === 1) {
      document.addEventListener("visibilitychange", this.follow);
      window.addEventListener(LIVE_SETTING_EVENT, this.follow);
      this.follow();
    } else if (this.marks) {
      listener(this.marks);
    }
    return () => {
      if (!this.listeners.delete(listener) || this.listeners.size > 0) return;
      document.removeEventListener("visibilitychange", this.follow);
      window.removeEventListener(LIVE_SETTING_EVENT, this.follow);
      this.rest();
      this.marks = null;
    };
  }

  /** Someone sees the page and has not paused it. */
  wanted(): boolean {
    return document.visibilityState === "visible" && window.localStorage.getItem(LIVE_SETTING_KEY) !== "0";
  }

  private follow = () => {
    if (!this.wanted()) this.rest();
    else if (!this.stream && !this.asking && this.timer === undefined) this.start();
  };

  private start() {
    if (typeof EventSource !== "undefined" && Date.now() >= this.streamAgainAt) this.openStream();
    else void this.ask();
  }

  private rest() {
    this.stream?.close();
    this.stream = null;
    this.asking?.abort();
    this.asking = null;
    clearTimeout(this.timer);
    this.timer = undefined;
  }

  private openStream() {
    const stream = new EventSource(`${this.base}?${TOPICS}`);
    this.stream = stream;
    const askInstead = () => {
      this.rest();
      this.streamAgainAt = Date.now() + STREAM_AGAIN_MS;
      void this.ask();
    };
    // A proxy that holds a stream back until it ends looks the same as a quiet one.
    this.timer = setTimeout(askInstead, FIRST_WORD_MS);
    stream.onmessage = (event) => {
      clearTimeout(this.timer);
      this.timer = undefined;
      this.tell(JSON.parse(event.data) as Marks);
    };
    // Otherwise the browser reconnects by itself, and is told the marks anew.
    stream.onerror = () => {
      if (stream.readyState === EventSource.CLOSED) askInstead();
    };
  }

  private async ask() {
    const asking = new AbortController();
    this.asking = asking;
    try {
      const response = await fetch(`${this.base}/marks?${TOPICS}`, { cache: "no-store", signal: asking.signal });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const marks = (await response.json()) as Marks;
      if (asking.signal.aborted) return;
      this.failures = 0;
      this.tell(marks);
    } catch {
      if (asking.signal.aborted) return;
      this.failures += 1;
    }
    if (this.asking !== asking) return;
    this.asking = null;
    this.timer = setTimeout(() => {
      this.timer = undefined;
      this.start();
    }, Math.min(ASK_EVERY_MS * 2 ** this.failures, ASK_AT_MOST_EVERY_MS));
  }

  private tell(marks: Marks) {
    this.marks = marks;
    for (const listener of [...this.listeners]) listener(marks);
  }
}

/**
 * Loads now, and again whenever the mark of the topic is another than the one loaded for,
 * a load failed, or what was loaded is older than `freshFor`. A page nobody sees loads nothing.
 */
export function keepLoaded(live: LiveMarks, topic: LiveTopic, load: LiveLoad, freshFor?: () => number | undefined) {
  const stopped = new AbortController();
  let current: string | undefined;
  let loadedFor: string | undefined;
  let loading = false;
  let asked = false;
  let failures = 0;
  let since = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const run = async () => {
    loading = true;
    asked = false;
    since = Date.now();
    const known = current;
    try {
      const mark = await load(stopped.signal);
      loadedFor = known ?? mark ?? undefined;
      failures = 0;
    } catch {
      failures += 1;
      since = Date.now();
    }
    loading = false;
    plan();
  };

  const wait = () => {
    if (asked) return 0;
    if (failures > 0) return Math.min(RETRY_MS * 2 ** (failures - 1), RETRY_AT_MOST_MS);
    if (current !== undefined && current !== loadedFor) return LOAD_GAP_MS;
    return freshFor?.() ?? (current === undefined ? FRESH_WITHOUT_MARKS_MS : FRESH_FOR_MS);
  };

  const plan = () => {
    clearTimeout(timer);
    if (loading || stopped.signal.aborted || !live.wanted()) return;
    const left = since + wait() - Date.now();
    if (left <= 0) void run();
    else timer = setTimeout(plan, left);
  };

  void run();
  document.addEventListener("visibilitychange", plan);
  window.addEventListener(LIVE_SETTING_EVENT, plan);
  const leave = live.listen((marks) => {
    current = marks[topic] ?? current;
    plan();
  });
  return {
    /** Loads now, or right after the load that is running. */
    reload: () => {
      asked = true;
      plan();
    },
    stop: () => {
      stopped.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", plan);
      window.removeEventListener(LIVE_SETTING_EVENT, plan);
      leave();
    },
  };
}

const pageMarks = new LiveMarks();

/**
 * Keeps what `load` reads up to date with a topic. A new `load` (its filters changed) replaces the
 * last one at once. Answers a function that loads again now, to call after a change made here.
 */
export function useLive(topic: LiveTopic, load: LiveLoad, freshFor?: () => number | undefined): () => void {
  const kept = useRef<ReturnType<typeof keepLoaded> | null>(null);
  useEffect(() => {
    kept.current = keepLoaded(pageMarks, topic, load, freshFor);
    return () => kept.current?.stop();
  }, [topic, load, freshFor]);
  return useCallback(() => kept.current?.reload(), []);
}
