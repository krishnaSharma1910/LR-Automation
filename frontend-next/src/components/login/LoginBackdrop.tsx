import type { CSSProperties } from 'react'

/**
 * The moving backdrop behind the sign-in page: two families of
 * flowing lines, each with a bright segment travelling along it,
 * plus a few outlined shapes drifting slowly at the edges.
 *
 * Everything is inline SVG animated by CSS (keyframes in
 * index.css), coloured from the active palette, so it recolours
 * with the Customizer and costs no animation library. The global
 * reduced-motion rule stops it, leaving a still composition.
 */

const VIEW_W = 1200
const VIEW_H = 800
const LINES = 8

interface FlowLine {
  d: string
  width: number
  trackOpacity: number
  glowOpacity: number
  duration: number
  delay: number
}

/** Deterministic, so the picture is identical on every render. */
function buildLines(offset: number): FlowLine[] {
  return Array.from({ length: LINES }, (_, i) => {
    const t = i / (LINES - 1)
    const y = 90 + offset + i * 82

    return {
      d: `M -120 ${y} C 280 ${y - 240 + i * 7}, 760 ${y + 280 - i * 9}, ${VIEW_W + 120} ${y - 80}`,
      width: 0.8 + t * 0.9,
      trackOpacity: 0.03 + t * 0.03,
      glowOpacity: 0.1 + t * 0.16,
      duration: 38 + ((i * 7) % 18),
      delay: -((i * 5.3) % 40),
    }
  })
}

const FAMILY_A = buildLines(0)
const FAMILY_B = buildLines(40)

function LineFamily({
  lines,
  color,
  transform,
}: {
  lines: FlowLine[]
  color: string
  transform?: string
}) {
  return (
    <g transform={transform} fill="none" strokeLinecap="round">
      {lines.map((line, index) => (
        <g key={index}>
          {/* The faint track the light travels along. */}
          <path d={line.d} stroke={color} strokeWidth={line.width} strokeOpacity={line.trackOpacity} />
          <path
            d={line.d}
            pathLength={1}
            stroke={color}
            strokeWidth={line.width + 0.6}
            strokeOpacity={line.glowOpacity}
            strokeDasharray="0.12 0.88"
            style={{
              animation: `path-flow ${line.duration}s linear ${line.delay}s infinite`,
            }}
          />
        </g>
      ))}
    </g>
  )
}

type Shape = 'circle' | 'square' | 'triangle' | 'plus' | 'ring'

const SHAPES: {
  shape: Shape
  className: string
  size: number
  duration: number
  dx: number
  dy: number
  rot: number
}[] = [
  { shape: 'ring', className: 'top-[12%] left-[8%]', size: 64, duration: 22, dx: 30, dy: -24, rot: 0 },
  { shape: 'square', className: 'top-[18%] right-[12%]', size: 44, duration: 26, dx: -26, dy: 30, rot: 70 },
  { shape: 'triangle', className: 'bottom-[16%] left-[14%]', size: 52, duration: 24, dx: 34, dy: 20, rot: -60 },
  { shape: 'plus', className: 'bottom-[22%] right-[9%]', size: 30, duration: 20, dx: -20, dy: -28, rot: 90 },
  { shape: 'circle', className: 'top-[48%] left-[4%]', size: 14, duration: 18, dx: 18, dy: -36, rot: 0 },
]

function ShapeGlyph({ shape, size }: { shape: Shape; size: number }) {
  const common = {
    width: size,
    height: size,
    viewBox: '0 0 40 40',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.6,
  }

  switch (shape) {
    case 'ring':
      return (
        <svg {...common}>
          <circle cx="20" cy="20" r="17" />
          <circle cx="20" cy="20" r="10" strokeOpacity={0.5} />
        </svg>
      )
    case 'square':
      return (
        <svg {...common}>
          <rect x="5" y="5" width="30" height="30" rx="8" />
        </svg>
      )
    case 'triangle':
      return (
        <svg {...common}>
          <path d="M20 5 L36 33 L4 33 Z" strokeLinejoin="round" />
        </svg>
      )
    case 'plus':
      return (
        <svg {...common} strokeWidth={2.4} strokeLinecap="round">
          <path d="M20 6 V34 M6 20 H34" />
        </svg>
      )
    case 'circle':
      return (
        <svg {...common} fill="currentColor" stroke="none">
          <circle cx="20" cy="20" r="18" />
        </svg>
      )
  }
}

export function LoginBackdrop() {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
      {/* Two slow-breathing glows in the palette colours. */}
      <div
        className="absolute -top-40 -left-40 size-[38rem] rounded-full blur-3xl"
        style={{
          background: 'color-mix(in oklch, var(--accent) 22%, transparent)',
          animation: 'glow-pulse 20s ease-in-out infinite',
        }}
      />
      <div
        className="absolute -right-40 -bottom-48 size-[40rem] rounded-full blur-3xl"
        style={{
          background: 'color-mix(in oklch, var(--accent-2) 18%, transparent)',
          animation: 'glow-pulse 24s ease-in-out -9s infinite',
        }}
      />

      {/* A fine dot grid, faded out towards the edges. */}
      <div
        className="absolute inset-0 opacity-[0.35] dark:opacity-[0.25]"
        style={{
          backgroundImage:
            'radial-gradient(color-mix(in oklch, var(--text-faint) 60%, transparent) 1px, transparent 1px)',
          backgroundSize: '22px 22px',
          maskImage: 'radial-gradient(ellipse 70% 60% at 50% 50%, black 10%, transparent 70%)',
        }}
      />

      <svg
        className="absolute inset-0 size-full"
        viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
        preserveAspectRatio="xMidYMid slice"
      >
        <LineFamily lines={FAMILY_A} color="var(--accent)" />
        <LineFamily
          lines={FAMILY_B}
          color="var(--accent-2)"
          transform={`translate(${VIEW_W} 0) scale(-1 1)`}
        />
      </svg>

      {SHAPES.map((item, index) => (
        <div
          key={index}
          className={`text-primary/20 absolute ${item.className}`}
          style={
            {
              '--dx': `${item.dx}px`,
              '--dy': `${item.dy}px`,
              '--rot': `${item.rot}deg`,
              animation: `shape-drift ${item.duration * 1.8}s ease-in-out ${-index * 4}s infinite`,
            } as CSSProperties
          }
        >
          <ShapeGlyph shape={item.shape} size={item.size} />
        </div>
      ))}
    </div>
  )
}
