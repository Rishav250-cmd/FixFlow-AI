// Styles and parts that several pages share, so they look the same everywhere.

export const BUTTON = 'rounded-md bg-slate-900 px-4 py-2 font-medium text-white hover:bg-slate-700 disabled:opacity-60'

export const QUIET_BUTTON =
  'rounded-md border border-slate-400 px-3 py-2 text-sm font-medium hover:bg-slate-100 disabled:opacity-50'

export const INPUT = 'mt-1 w-full rounded-md border border-slate-400 bg-white px-3 py-2 disabled:bg-slate-100'

/** The red box for errors. With onRetry it also offers to try again. */
export function Failure({ message, onRetry }) {
  return (
    <div role="alert" className="rounded-md bg-red-50 px-3 py-2 text-red-800">
      <p>{message}</p>
      {onRetry && <button type="button" onClick={onRetry} className={`my-2 ${QUIET_BUTTON}`}>Try again</button>}
    </div>
  )
}

/** One line of a <dl>. A field without a value is left out. */
export function Row({ label, children }) {
  return children ? (
    <div className="py-3 sm:grid sm:grid-cols-3 sm:gap-4">
      <dt className="text-sm font-medium text-slate-600">{label}</dt>
      <dd className="break-words whitespace-pre-line sm:col-span-2">{children}</dd>
    </div>
  ) : null
}
