import { useId } from 'react'

export interface TabOption<K extends string> {
  key: K
  label: string
}

/** Selector de una opción entre pocas (temporada regular / playoffs). */
export function Segmented<K extends string>({ label, options, value, onChange }: {
  label: string; options: TabOption<K>[]; value: K; onChange: (key: K) => void
}) {
  const name = useId()
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <label key={o.key} className={o.key === value ? 'active' : undefined}>
          <input type="radio" name={name} value={o.key} checked={o.key === value} onChange={() => onChange(o.key)} />
          {o.label}
        </label>
      ))}
    </div>
  )
}
