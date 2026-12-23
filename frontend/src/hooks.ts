import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { type ApiError, get } from "./api.ts";
import { lang, subscribe, theme } from "./i18n/index.ts";

/** Draw again when the language or colours change. */
export function useChoices(): void {
  useSyncExternalStore(subscribe, () => `${lang} ${theme}`);
}

/** Load from the API, keeping the old data on screen while new data arrives. */
export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(false);
  const latest = useRef(0);

  const reload = useCallback(async () => {
    const mine = ++latest.current;
    if (path === null) {
      setData(null);
      setError(null);
      return;
    }
    setLoading(true);
    try {
      const value = await get<T>(path);
      if (mine === latest.current) {
        setData(value);
        setError(null);
      }
    } catch (problem) {
      if (mine === latest.current) setError(problem as ApiError);
    } finally {
      if (mine === latest.current) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { data, error, loading, reload, setData };
}

const CHANGED = "milao-navigate";

export function navigate(to: string, replace = false): void {
  history[replace ? "replaceState" : "pushState"](null, "", to);
  dispatchEvent(new Event(CHANGED));
}

export function useLocation(): URL {
  const [href, setHref] = useState(window.location.href);
  useEffect(() => {
    const update = () => setHref(window.location.href);
    addEventListener("popstate", update);
    addEventListener(CHANGED, update);
    return () => {
      removeEventListener("popstate", update);
      removeEventListener(CHANGED, update);
    };
  }, []);
  return new URL(href);
}

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** A number that runs up to its value, for the one figure the page is about. */
export function useCountUp(target: number): number {
  const [shown, setShown] = useState(target);
  const from = useRef(0);
  useEffect(() => {
    const begin = from.current;
    from.current = target;
    if (begin === target || calm() || document.hidden) {
      setShown(target);
      return;
    }
    let frame = 0;
    const started = performance.now();
    const step = (now: number) => {
      const done = Math.min(1, (now - started) / 700);
      setShown(done === 1 ? target : Math.round((begin + (target - begin) * (1 - (1 - done) ** 3)) / 100) * 100);
      if (done < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target]);
  return shown;
}
