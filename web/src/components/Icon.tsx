const PATHS = {
  print: 'M4 6V2h8v4M4 12H2V6h12v6h-2M4 10h8v4H4zM11 8h1',
  layers: 'M1 5l7-3 7 3-7 3zM1 8l7 3 7-3M1 11l7 3 7-3',
  factory: 'M1.5 14V7l4 3V7l4 3 1-8h3l1 12zM5 12h.1M8 12h.1',
  data: 'M2 4a6 2.3 0 1 0 12 0 6 2.3 0 1 0-12 0v8a6 2.3 0 0 0 12 0V4M2 8a6 2.3 0 0 0 12 0',
  plan: 'M2 4h12v10H2zM5 2v4m6-4v4M2 8h12',
  compare: 'M8 2v12M3 4h10M5 14h6M3 4l-2 6h4zM13 4l-2 6h4z',
  buying: 'M1 2h2l2 8h8l2-6H4M6 13h.3M12 13h.3',
  rules: 'M2 4h3m3 0h6M5 2.5h3v3H5zM2 11h7m3 0h2M9 9.5h3v3H9z',
  refresh: 'M14 7a6 6 0 1 0-1 5M14 3v4h-4',
  verified: 'M14.5 8a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0M5 8l2 2 4-4',
  next: 'M2 8h12M9 3l5 5-5 5',
  collapse: 'M1.5 2.5h13v11h-13zM6 3v10M11 6L9 8l2 2',
  expand: 'M1.5 2.5h13v11h-13zM6 3v10M9 6l2 2-2 2',
  arrow: 'M14 8H2m5-5L2 8l5 5',
  more: 'M3 8h.01M8 8h.01M13 8h.01',
  close: 'M4 4l8 8M12 4l-8 8',
  down: 'M4 6l4 4 4-4',
  back: 'M10 3L5 8l5 5',
  forward: 'M6 3l5 5-5 5',
  up: 'M8 13V3M4 7l4-4 4 4',
  downward: 'M8 3v10M4 9l4 4 4-4',
  plus: 'M8 3v10M3 8h10',
  minus: 'M3 8h10',
  check: 'M3 8.5l3.5 3.5L13 4.5',
  pencil: 'M3 13l.7-3L10.5 3.2a1 1 0 0 1 1.4 0l.9.9a1 1 0 0 1 0 1.4L6 12.3 3 13z',
  trash: 'M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.5 8.5h6l.5-8.5M6.8 7v3.8M9.2 7v3.8',
  copy: 'M6 6h7v7H6zM10 6V3H3v7h3',
  download: 'M8 2.5v7.5M4.8 7L8 10.2 11.2 7M3 13.5h10',
  upload: 'M8 10.5V3M4.8 6L8 2.8 11.2 6M3 13.5h10',
  lock: 'M4 7.5h8v6H4zM5.5 7.5V5a2.5 2.5 0 0 1 5 0v2.5',
  unlock: 'M4 7.5h8v6H4zM5.5 7.5V5a2.5 2.5 0 0 1 4.8-1',
  undo: 'M5.5 3L2.5 6l3 3M3 6h6.5a3.5 3.5 0 0 1 0 7H6',
  search: 'M7 11.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM10.3 10.3L14 14',
  warning: 'M8 2.5l6 11H2zM8 6.5v3.2M8 11.6h.01',
  problem: 'M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12zM8 5v3.6M8 10.9h.01',
  info: 'M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12zM8 7.4V11M8 5.1h.01',
} as const

export type IconName = keyof typeof PATHS

/** Always decoration for assistive tech: the control or text around it carries the name. */
export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={name === 'more' ? 2.2 : 1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{ flex: 'none' }}
    >
      <path d={PATHS[name]} />
    </svg>
  )
}
