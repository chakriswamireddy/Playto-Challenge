export default function Spinner({ size = 'md' }) {
  const sizeClass = size === 'sm' ? 'h-4 w-4' : size === 'lg' ? 'h-12 w-12' : 'h-8 w-8'
  return (
    <div
      className={`animate-spin rounded-full border-2 border-gray-200 border-t-sky-500 ${sizeClass}`}
      role="status"
      aria-label="Loading"
    />
  )
}
