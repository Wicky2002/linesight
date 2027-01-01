/** A few line icons (24px grid, 1.75 stroke, currentColor). */
import type { SVGProps } from 'react'

type P = SVGProps<SVGSVGElement> & { size?: number }
function Svg({ size = 16, children, ...rest }: P) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden {...rest}>
      {children}
    </svg>
  )
}

export const MicIcon = (p: P) => (
  <Svg {...p}>
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
  </Svg>
)
export const SunIcon = (p: P) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </Svg>
)
export const MoonIcon = (p: P) => (
  <Svg {...p}>
    <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
  </Svg>
)
export const MonitorIcon = (p: P) => (
  <Svg {...p}>
    <rect x="3" y="4" width="18" height="12" rx="2" />
    <path d="M8 20h8M12 16v4" />
  </Svg>
)
export const UploadIcon = (p: P) => (
  <Svg {...p}>
    <path d="M12 15V4M7 9l5-5 5 5M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" />
  </Svg>
)

const LETTERS =
  'M0 0h15.4v39.8h-15.4zM0 45H15.4V70H72.8V84.8H0zM96.9 0h15.6v39.8h-15.6zM96.9 45h15.6v39.8h-15.6zM141.4 39.8V10.5A10 10 0 0 1 158.6 3.6L191.6 39.8H171.2L155.7 24.1V39.8zM213.9 0h14.6v39.8h-14.6zM228.5 45V74.3A10 10 0 0 1 211.3 81.2L178.3 45H198.7L214.2 60.7V45zM141.4 45h14.6v39.8h-14.6zM256.4 39.8V0H331.6V15.2H271.6V39.8zM256.4 45V84.8H331.6V69.6H271.6V45zM281.9 36h47.2v3.8h-47.2zM281.9 45h47.2v3.8h-47.2zM442 0H380.2A24 24 0 0 0 356.2 24V29.6H371.4V24A8.8 8.8 0 0 1 380.2 15.2H442zM430.8 55.2V60.8A8.8 8.8 0 0 1 422 69.6H358.4V84.8H422A24 24 0 0 0 446 60.8V55.2zM472.6 0h15.6v39.8h-15.6zM472.6 45h15.6v39.8h-15.6zM600.6 0H556.6A42.4 42.4 0 0 0 514.3 39.8H529.5A27.2 27.2 0 0 1 556.6 15.2H600.6zM514.3 45A42.4 42.4 0 0 0 556.6 84.8H605.8V45H553.6V48.8H590.6V69.6H556.6A27.2 27.2 0 0 1 529.5 45zM553.6 36h52.2v3.8h-52.2zM633.2 0h15.4v39.8h-15.4zM633.2 45h15.4v39.8h-15.4zM658.8 36H701V0H716.2V39.8H658.8zM658.8 48.8H701V84.8H716.2V45H658.8zM739.2 0H819.2V15.2H786.8V39.8H771.6V15.2H739.2zM771.6 45h15.2v39.8h-15.2z'
const NEEDLE =
  'M467 42.4C445.9 37.6 424.8 34.4 402.5 34.4C383.9 34.4 377.7 33 364.1 33C350.4 33 343 37.23 343 42.4C343 47.57 350.4 51.8 364.1 51.8C377.7 51.8 383.9 50.4 402.5 50.4C424.8 50.4 445.9 47.2 467 42.4zM355.6 38.4A4 4 0 0 0 355.6 46.4H377A4 4 0 0 0 377 38.4z'

/** The LineSight name. The middle stroke of the S is a sewing needle, in the accent colour. */
export function Wordmark({ width = 168 }: { width?: number }) {
  return (
    <svg width={width} viewBox="0 0 819.2 84.8" role="img" aria-label="LineSight" className="wordmark">
      <path fill="currentColor" d={LETTERS} />
      <path className="needle" fillRule="evenodd" d={NEEDLE} />
    </svg>
  )
}
