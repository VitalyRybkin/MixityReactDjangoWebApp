import { TextField } from '@mui/material'

const groupingSpaces = /\s/g

function formatPrice(value) {
    const [whole, fraction] = String(value ?? '').split(/[.,]/)
    const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0')
    return fraction === undefined ? grouped : `${grouped},${fraction}`
}

export default function PriceField({ value, onChange, ...props }) {
    const formattedValue = formatPrice(value)

    function handleChange(event) {
        const input = event.target
        const entered = input.value
        const caret = input.selectionStart ?? entered.length
        const rawValue = entered.replace(groupingSpaces, '').replace(',', '.')

        if (!/^-?\d*(?:\.\d*)?$/.test(rawValue)) {
            input.value = formattedValue
            input.setSelectionRange(Math.max(0, caret - 1), Math.max(0, caret - 1))
            return
        }

        const formatted = formatPrice(rawValue)
        if (entered !== formatted) {
            let characters = entered.slice(0, caret).replace(groupingSpaces, '').length
            let formattedCaret = 0
            while (characters > 0 && formattedCaret < formatted.length) {
                if (formatted[formattedCaret] !== '\u00a0') characters -= 1
                formattedCaret += 1
            }
            input.value = formatted
            input.setSelectionRange(formattedCaret, formattedCaret)
        }

        onChange(rawValue)
    }

    return (
        <TextField
            {...props}
            value={formattedValue}
            onChange={handleChange}
            slotProps={{ htmlInput: { inputMode: 'decimal' } }}
        />
    )
}
