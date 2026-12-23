/** The mark: an order and a payment stand apart, and a tick joins them into an M.
 *  M for Milao, মিলাও, "make it match". */
export function Mark({ size = 40, moving = false, title }: { size?: number; moving?: boolean; title?: string }) {
  return (
    <svg
      className={moving ? "logo moving" : "logo"}
      viewBox="0 0 64 64"
      width={size}
      height={size}
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
    >
      <path className="logo-left" d="M13 53V31" />
      <path className="logo-right" d="M51 53V13" />
      <path className="logo-tick" d="M13 27 27 41 51 11" pathLength={1} />
    </svg>
  );
}

export function Loading({ label }: { label: string }) {
  return (
    <div className="loading" role="status">
      <Mark size={56} moving title={label} />
    </div>
  );
}
