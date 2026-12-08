import { FormControlLabel, Switch } from '@mui/material'

export default function RowTooltipsSwitch({ checked, onChange }) {
    return (
        <FormControlLabel
            sx={{ m: 0, mr: 1 }}
            label="Подсказки"
            control={
                <Switch
                    size="small"
                    checked={checked}
                    onChange={(event) => onChange(event.target.checked)}
                    slotProps={{ input: { role: 'switch' } }}
                />
            }
        />
    )
}
