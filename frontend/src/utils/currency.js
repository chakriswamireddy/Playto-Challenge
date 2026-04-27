const INR_FORMAT = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  minimumFractionDigits: 2,
})

export function formatPaise(paise) {
  if (paise === null || paise === undefined) return '₹—'
  return INR_FORMAT.format(paise / 100)
}

export function rupeesToPaise(rupeesStr) {
  const rupees = parseFloat(rupeesStr)
  if (isNaN(rupees) || rupees <= 0) return null
  return Math.round(rupees * 100)
}
