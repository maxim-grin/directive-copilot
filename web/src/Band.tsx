// Fixed star positions (x, y, r) in a 1200x200 box: stars never move.
const STARS: [number, number, number][] = [
  [80, 30, 1.5],
  [190, 70, 1],
  [300, 22, 1.2],
  [410, 55, 1.5],
  [520, 25, 1],
  [640, 62, 1.2],
  [760, 20, 1.5],
  [860, 58, 1],
  [960, 32, 1.2],
  [1060, 66, 1.5],
  [1130, 24, 1],
  [1170, 80, 1.2],
];

/** Decorative night sky with a low rolling horizon; it holds no text. */
export default function Band({ compact }: { compact: boolean }) {
  return (
    <svg
      className="band"
      data-compact={compact}
      viewBox="0 0 1200 200"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
      focusable="false"
    >
      {STARS.map(([x, y, r]) => (
        <circle key={`${x}-${y}`} cx={x} cy={y} r={r} fill="currentColor" />
      ))}
      <path
        d="M0 200V172C150 150 300 186 470 170S800 146 960 168 1120 160 1200 154V200Z"
        fill="var(--bg)"
      />
    </svg>
  );
}
