import { useEffect, useState } from 'react';

/** Ticking clock for the top bar; refreshes once per minute by default. */
export const useClock = (intervalMs = 60_000) => {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);

  return now;
};
