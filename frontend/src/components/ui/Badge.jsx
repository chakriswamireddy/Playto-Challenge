const STATUS_STYLES = {
  pending:    'bg-yellow-100 text-yellow-800 border border-yellow-200',
  processing: 'bg-blue-100 text-blue-800 border border-blue-200',
  completed:  'bg-green-100 text-green-800 border border-green-200',
  failed:     'bg-red-100 text-red-800 border border-red-200',
}

const STATUS_LABELS = {
  pending:    'Pending',
  processing: 'Processing',
  completed:  'Completed',
  failed:     'Failed',
}

const STATUS_DOTS = {
  pending:    'bg-yellow-400',
  processing: 'bg-blue-400 animate-pulse',
  completed:  'bg-green-400',
  failed:     'bg-red-400',
}

export default function Badge({ status }) {
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium ${STATUS_STYLES[status] || 'bg-gray-100 text-gray-600 border border-gray-200'}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${STATUS_DOTS[status] || 'bg-gray-400'}`} />
      {STATUS_LABELS[status] || status}
    </span>
  )
}
