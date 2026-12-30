import { useId } from "react";

const STARS = Array.from({ length: 46 }, (_, index) => ({
  x: (index * 379) % 1200,
  y: (index * 197) % 330,
  r: 0.7 + (index % 4) * 0.35,
}));

/** A layered landscape. Colours come from the scene's CSS variables. */
export function Sky({ scene, sun = null, className = "", style }) {
  const id = useId();
  return (
    <div className={`sky ${scene} ${className}`} style={style} aria-hidden="true">
      {sun !== null && <span className="sun" style={{ "--rise": sun }} />}
      <svg viewBox="0 0 1200 520" preserveAspectRatio="xMidYMax slice">
        <defs>
          <linearGradient id={`${id}haze`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#fff" stopOpacity="0" />
            <stop offset="1" stopColor="#fff" stopOpacity="0.16" />
          </linearGradient>
        </defs>
        {scene === "night" && STARS.map((star) => (
          <circle key={`${star.x}-${star.y}`} cx={star.x} cy={star.y} r={star.r} fill="#fff" opacity="0.65" />
        ))}
        <rect y="250" width="1200" height="180" fill={`url(#${id}haze)`} />
        <path className="ridge far" d="M0 398C120 352 214 330 318 362S520 424 640 376 846 306 962 340 1120 402 1200 372V520H0Z" />
        <path className="ridge mid" d="M0 440C150 398 262 408 392 436S640 470 772 424 1010 384 1200 432V520H0Z" />
        <path className="ridge near" d="M0 482C190 446 340 462 520 482S872 500 1010 470 1140 456 1200 464V520H0Z" />
      </svg>
    </div>
  );
}
