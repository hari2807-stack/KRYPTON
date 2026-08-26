export function ErrorState({
  title,
  message,
  actionLabel,
  onAction,
}: {
  title: string
  message: string
  actionLabel?: string
  onAction?: () => void
}) {
  return (
    <div className="glass error-banner">
      <p className="kicker">Attention</p>
      <h2 style={{ margin: '0 0 0.5rem' }}>{title}</h2>
      <p className="lede">{message}</p>
      {onAction && actionLabel ? (
        <button className="btn" onClick={onAction} type="button">
          {actionLabel}
        </button>
      ) : null}
    </div>
  )
}

export function EmptyState({ title, message }: { title: string; message: string }) {
  return (
    <div className="glass empty-state">
      <p className="kicker">Quiet for now</p>
      <h3 style={{ margin: '0 0 0.4rem' }}>{title}</h3>
      <p className="lede">{message}</p>
    </div>
  )
}
