import PriceField from '../../../components/ui/PriceField.jsx'

import { repairSpecificationListSx as sx } from './RepairSpecificationList.styles.js'

export default function RepairRebillAmountField({ row, onChange, error, disabled }) {
    return (
        <PriceField
            size="small"
            label="К перевыставлению, ₽"
            value={row.rebill_amount}
            onChange={(value) => onChange(row.id, { rebill_amount: value })}
            disabled={disabled || !row.is_rebillable}
            required={row.is_rebillable}
            error={Boolean(error)}
            helperText={error || ''}
            sx={sx.priceField}
        />
    )
}
