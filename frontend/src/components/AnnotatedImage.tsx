import type { ReactNode } from 'react'

/** A photo with an SVG overlay in Gemini's 0–1000 coordinate space. */
export function AnnotatedImage({ src, alt, children }: { src: string; alt: string; children: ReactNode }) {
  return (
    <div className="annotated">
      <img src={src} alt={alt} />
      <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden>
        {children}
      </svg>
    </div>
  )
}

/** box_2d = [ymin, xmin, ymax, xmax] */
export function Box({ box, color, label }: { box: number[]; color: string; label?: string }) {
  const [y0, x0, y1, x1] = box
  return (
    <g>
      <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} fill="none" stroke={color} strokeWidth={6} vectorEffect="non-scaling-stroke" />
      {label && (
        <text x={x0 + 6} y={Math.max(y0 - 10, 30)} fill={color} fontSize={34} fontWeight={700} stroke="#fff" strokeWidth={6} paintOrder="stroke">
          {label}
        </text>
      )}
    </g>
  )
}

/** A measured line between two [y, x] points. */
export function Ruler({ points, color, label }: { points: number[][]; color: string; label?: string }) {
  if (points.length < 2) return null
  const [[ya, xa], [yb, xb]] = points
  return (
    <g>
      <line x1={xa} y1={ya} x2={xb} y2={yb} stroke={color} strokeWidth={4} vectorEffect="non-scaling-stroke" />
      <circle cx={xa} cy={ya} r={10} fill={color} />
      <circle cx={xb} cy={yb} r={10} fill={color} />
      {label && (
        <text x={(xa + xb) / 2 + 10} y={(ya + yb) / 2 - 12} fill={color} fontSize={32} fontWeight={700} stroke="#fff" strokeWidth={6} paintOrder="stroke">
          {label}
        </text>
      )}
    </g>
  )
}
