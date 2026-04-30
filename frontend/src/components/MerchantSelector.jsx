import { useQuery } from '@tanstack/react-query'
import { fetchMerchants } from '../api/merchants'

export default function MerchantSelector({ value, onChange }) {
  const { data: merchants = [], isLoading, isError } = useQuery({
    queryKey: ['merchants'],
    queryFn: fetchMerchants,
    staleTime: 60_000,
  })

  return (
    <div className="flex flex-col gap-1">
      <select
        value={value || ''}
        onChange={(e) => onChange(e.target.value)}
        className="px-3 py-2 border border-gray-200 rounded-lg text-sm bg-white
                   focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-transparent
                   text-gray-700 min-w-[180px] cursor-pointer"
      >
        <option value="" disabled>
          {isLoading ? 'Loading merchants…' : isError ? 'Error loading' : 'Select merchant'}
        </option>
        
        { merchants.length> 0 &&  merchants.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name}
          </option>
        ))}
      </select>
    </div>
  )
}
