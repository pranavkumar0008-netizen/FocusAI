import { type MotionValue, motion, useMotionValue, useSpring, useTransform } from "motion/react";
import { type CSSProperties, memo, useEffect, useMemo } from "react";
import { darknessAt, lightAt, SKY_LAYERS, skyAt } from "../lib/sky.ts";

const WIDTH = 1600;
const HEIGHT = 900;

interface Ridge { base: number; waves: [size: number, length: number, shift: number][] }

/** Each hill is a sum of waves, so trees can stand exactly on its edge. */
const RIDGES: Ridge[] = [
  { base: 560, waves: [[46, 520, 0.4], [18, 210, 1.3], [6, 90, 0.2]] },
  { base: 640, waves: [[40, 640, 2.1], [14, 240, 0.5], [4, 80, 1.1]] },
  { base: 722, waves: [[34, 720, 4.0], [12, 260, 2.6]] },
  { base: 806, waves: [[26, 900, 1.2], [8, 320, 0.7]] },
];

const edge = ({ base, waves }: Ridge, x: number) =>
  base + waves.reduce((sum, [size, length, shift]) => sum + size * Math.sin((x / length) * Math.PI * 2 + shift), 0);

function outline(ridge: Ridge) {
  const points = [];
  for (let x = -80; x <= WIDTH + 80; x += 16) points.push(`${x} ${edge(ridge, x).toFixed(1)}`);
  return `M${points.join("L")}V${HEIGHT + 80}H-80Z`;
}

/** Steady pseudo-random numbers, so the view is the same every time. */
const scatter = (index: number, salt: number) => {
  const value = Math.sin(index * 127.1 + salt * 311.7) * 43758.5453;
  return value - Math.floor(value);
};

function pines(ridge: Ridge, count: number, size: number, salt: number) {
  return Array.from({ length: count }, (_, index) => {
    // Trees gather into groups instead of standing evenly.
    const group = scatter(Math.floor(index / 6), salt) * WIDTH;
    const x = group + (scatter(index, salt + 1) - 0.5) * 230;
    const tall = size * (0.55 + scatter(index, salt + 2) * 0.75);
    const y = edge(ridge, x) + 5;
    const wide = tall * 0.21;
    return `M${x} ${y - tall}l${wide * 0.6} ${tall * 0.36}h${-wide * 0.24}l${wide * 0.56} ${tall * 0.3}h${-wide * 0.26}l${wide * 0.6} ${tall * 0.34}h${-wide * 2.52}l${wide * 0.6} ${-tall * 0.34}h${-wide * 0.26}l${wide * 0.56} ${-tall * 0.3}h${-wide * 0.24}Z`;
  }).join("");
}

const HILLS = RIDGES.map((ridge, index) => ({
  hill: outline(ridge),
  trees: index === 0 ? "" : pines(ridge, [0, 46, 34, 26][index]!, [0, 26, 46, 84][index]!, index * 7),
  depth: [7, 14, 24, 40][index]!,
}));

const STARS = Array.from({ length: 110 }, (_, index) => ({
  x: scatter(index, 1) * WIDTH, y: scatter(index, 2) * 520, r: 0.6 + scatter(index, 3) ** 3 * 1.7, group: index % 3,
}));
const FIREFLIES = Array.from({ length: 16 }, (_, index) => ({
  left: `${4 + scatter(index, 21) * 92}%`, top: `${66 + scatter(index, 22) * 28}%`,
  "--drift": `${(scatter(index, 23) - 0.5) * 120}px`, "--lift": `${-20 - scatter(index, 24) * 60}px`,
  animationDelay: `${-scatter(index, 25) * 14}s`, animationDuration: `${9 + scatter(index, 26) * 9}s`,
}) as CSSProperties);
const CLOUDS = [
  { top: "9%", size: 460, seconds: 190, delay: -60 },
  { top: "20%", size: 320, seconds: 150, delay: -120 },
  { top: "31%", size: 560, seconds: 240, delay: -20 },
];

const cabinX = 1090;
const cabinY = edge(RIDGES[2]!, cabinX);

const Hills = memo(function Hills({ x, y }: { x: MotionValue<number>; y: MotionValue<number> }) {
  return HILLS.map((item, index) => <Hill key={item.depth} {...item} index={index} x={x} y={y} />);
});

function Hill({ hill, trees, depth, index, x, y }: (typeof HILLS)[number] & { index: number; x: MotionValue<number>; y: MotionValue<number> }) {
  const left = useTransform(x, (value) => -value * depth);
  const top = useTransform(y, (value) => -value * depth * 0.35);
  return (
    <motion.svg className={`hill hill-${index + 1}`} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} preserveAspectRatio="xMidYMax slice" style={{ x: left, y: top }}>
      <path d={trees + hill} />
      {index === 2 && (
        <g className="cabin" transform={`translate(${cabinX} ${cabinY})`}>
          <path className="cabin-wall" d="M-19 8v-20h38v20Z" />
          <path className="cabin-roof" d="M-25-11 0-28 25-11Z M9-31h6v14h-6Z" />
          <path className="cabin-window" d="M-11-7h8v8h-8Z M4-7h8v8h-8Z" />
          <g className="smoke"><circle cx="12" cy="-34" r="3" /><circle cx="12" cy="-34" r="4" /><circle cx="12" cy="-34" r="3.5" /></g>
        </g>
      )}
      {index === 3 && <rect className="ground" x="-80" y="820" width={WIDTH + 160} height="200" />}
    </motion.svg>
  );
}

const Stars = memo(function Stars() {
  return (
    <svg className="stars" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} preserveAspectRatio="xMidYMin slice">
      {[0, 1, 2].map((group) => (
        <g key={group} className={`twinkle twinkle-${group}`}>
          {STARS.filter((star) => star.group === group).map((star) => <circle key={star.x} cx={star.x} cy={star.y} r={star.r} />)}
        </g>
      ))}
      <path className="shooting-star" d="M0 0-90-34" />
    </svg>
  );
});

const Weather = memo(function Weather() {
  return (
    <>
      <div className="clouds">
        {CLOUDS.map((cloud) => (
          <i key={cloud.top} style={{ top: cloud.top, width: cloud.size, animationDuration: `${cloud.seconds}s`, animationDelay: `${cloud.delay}s` }} />
        ))}
      </div>
      <svg className="birds" viewBox="0 0 120 40">
        <path d="M4 20q7-8 13 0q6-8 13 0 M44 9q6-7 11 0q5-7 11 0 M78 25q6-7 11 0q5-7 11 0" />
      </svg>
    </>
  );
});

/** The whole window sits in this view, lit for the given minute of the day. */
export function Landscape({ minute, lit, still, open }: { minute: number; lit: boolean; still: boolean; open: boolean }) {
  const pointerX = useMotionValue(0);
  const pointerY = useMotionValue(0);
  const x = useSpring(pointerX, { stiffness: 38, damping: 16 });
  const y = useSpring(pointerY, { stiffness: 38, damping: 16 });
  const skyX = useTransform(x, (value) => value * 5);

  useEffect(() => {
    if (still) return;
    const move = (event: PointerEvent) => {
      pointerX.set((event.clientX / window.innerWidth) * 2 - 1);
      pointerY.set((event.clientY / window.innerHeight) * 2 - 1);
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => window.removeEventListener("pointermove", move);
  }, [pointerX, pointerY, still]);

  const style = useMemo(() => {
    const colours = skyAt(minute);
    const { isSun, height, progress } = lightAt(minute);
    return {
      ...Object.fromEntries(SKY_LAYERS.map((layer) => [`--${layer}`, colours[layer]])),
      "--dark": darknessAt(minute),
      // Between the heading and the dial, or right across when only the timer is shown.
      "--light-x": `${open ? 62 + progress * 26 : 57 + progress * 4}%`,
      "--light-y": `${66 - height * 50}%`,
      "--sun-on": isSun ? 1 : 0,
    } as CSSProperties;
  }, [minute, open]);

  return (
    <div className={`landscape ${lit ? "lit" : ""}`} style={style} aria-hidden="true">
      <Stars />
      <motion.div className="sky-light" style={{ x: skyX }}><i className="sun" /><i className="moon" /></motion.div>
      <Weather />
      <Hills x={x} y={y} />
      <div className="fireflies">{FIREFLIES.map((firefly, index) => <i key={index} style={firefly} />)}</div>
    </div>
  );
}
