import { useLayoutEffect, useRef, useState } from "react";

// Carry only the last loaded illustration across the two independent homes.
// A new selection replaces the pending <img>, never the visible one.
export function HomeArtwork({ artwork, src, mode, part, alt = "" }) {
  const [front, setFront] = useState(() => artwork.current);
  const [back, setBack] = useState(null);
  const image = useRef(null);
  const pending = front?.src !== src;
  const previous = pending ? front : back;

  function loaded() {
    if (!pending || !image.current?.complete || !image.current.naturalWidth) return;
    const next = { src, mode, part };
    artwork.current = next;
    setBack(window.matchMedia?.("(prefers-reduced-motion: no-preference)").matches ? front : null);
    setFront(next);
  }

  // A quick A → B → A can reuse an already loaded image without another load event.
  useLayoutEffect(loaded, [src]);

  return (
    <>
      {previous && <img key={previous.src} src={previous.src} alt="" draggable="false"
        data-art={previous.mode} data-part={previous.part} aria-hidden="true" />}
      <img key={src} ref={image} src={src} alt={alt} draggable="false" fetchPriority="high"
        data-art={mode} data-part={part} data-current=""
        className={pending && previous ? "art-pending" : !pending && back ? "art-arrive" : undefined}
        onLoad={loaded} onAnimationEnd={() => setBack(null)}
        onError={event => {
          if (event.currentTarget !== image.current) return;
          event.currentTarget.hidden = true;
          artwork.current = null;
          setFront(null);
          setBack(null);
        }} />
    </>
  );
}
