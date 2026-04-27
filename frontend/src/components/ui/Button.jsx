import Spinner from './Spinner'

export default function Button({
  children,
  onClick,
  disabled,
  loading,
  variant = 'primary',
  className = '',
  type = 'button',
}) {
  const base = 'inline-flex items-center justify-center gap-2 font-medium rounded-lg transition-colors disabled:opacity-60 disabled:cursor-not-allowed px-4 py-2.5 text-sm'
  const variants = {
    primary: 'bg-sky-600 hover:bg-sky-700 text-white',
    secondary: 'bg-gray-100 hover:bg-gray-200 text-gray-700',
    danger: 'bg-red-600 hover:bg-red-700 text-white',
  }

  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled || loading}
      className={`${base} ${variants[variant]} ${className}`}
    >
      {loading ? <><Spinner size="sm" /> Processing…</> : children}
    </button>
  )
}
