import { useEffect, useRef } from "react";

/** For a heading that appears above what the player was looking at: takes them, and a screen reader, up to it. */
export function useArrival<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    ref.current?.focus({ preventScroll: true });
    const box = ref.current?.closest(".game-scroll");
    if (box) box.scrollTop = 0;
    window.scrollTo({ top: 0 });
  }, []);
  return ref;
}
