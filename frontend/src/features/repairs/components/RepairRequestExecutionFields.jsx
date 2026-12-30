import { Box, TextField, Typography } from '@mui/material'

import AppSelectField from '../../../components/AppSelectField.jsx'
import { fieldsetStyles, repairRequestFormSx as sx } from '../RepairRequestForm.styles.js'
import { repairLogisticsLabels } from '../utils/repair.request.presentation.js'
import { locationOptions, statusOptions } from '../utils/request.form.constants.js'

import RepairAfterReturnField from './RepairAfterReturnField.jsx'
import RepairFilesSection from './RepairFilesSection.jsx'

const toSelectOptions = (options) =>
    Object.entries(options).map(([id, name]) => ({
        id,
        name,
    }))

export default function RepairRequestExecutionFields({
    form,
    onChange,
    onSelectChange,
    onAfterReturnChange,

    requestId,
    closingFiles,
    onUploadFile,
    onDeleteFile,
    onViewFile,
    uploadingFile,
    deletingFileId,
    disabled,
}) {
    return (
        <Box component="fieldset" sx={[fieldsetStyles, sx.fieldset]}>
            <Typography component="legend" variant="caption" sx={sx.legend}>
                Выполнение заявки:
            </Typography>

            <Box sx={sx.fields}>
                <TextField
                    label="Дата закрытия заявки"
                    type="date"
                    size="small"
                    value={form.closing_date || ''}
                    onChange={onChange('closing_date')}
                    disabled={disabled}
                    slotProps={{ inputLabel: { shrink: true } }}
                    sx={sx.field}
                />

                <TextField
                    label="З/Н №"
                    size="small"
                    value={form.request_number ?? ''}
                    onChange={onChange('request_number')}
                    disabled={disabled}
                    slotProps={{ htmlInput: { maxLength: 20 } }}
                    sx={[sx.field, { mt: 2 }]}
                />

                <AppSelectField
                    id="repair-status"
                    label="Статус"
                    value={form.status}
                    options={toSelectOptions(statusOptions)}
                    onChange={(value) => onSelectChange('status', value)}
                    disabled={disabled}
                    includeAll={false}
                    fullWidth
                />

                <AppSelectField
                    id="repair-location"
                    label="Место выполнения"
                    value={form.location}
                    options={toSelectOptions(locationOptions)}
                    onChange={(value) => onSelectChange('location', value)}
                    disabled={disabled}
                    includeAll={false}
                    fullWidth
                />
                {form.location === 'site' && (
                    <AppSelectField
                        id="repair-logistics-type"
                        label="Операция на объекте"
                        value={form.logistics_type ?? 'repair'}
                        options={toSelectOptions({ repair: 'Ремонт', ...repairLogisticsLabels })}
                        onChange={(value) => onSelectChange('logistics_type', value === 'repair' ? null : value)}
                        disabled={disabled}
                        includeAll={false}
                        fullWidth
                    />
                )}
                <RepairAfterReturnField
                    location={form.location}
                    isAfterReturn={form.is_after_return}
                    onChange={onAfterReturnChange}
                    requestId={requestId}
                    disabled={disabled}
                />
            </Box>

            <Box sx={sx.filesSection}>
                <RepairFilesSection
                    title="Файлы закрытия"
                    files={closingFiles}
                    onUpload={onUploadFile}
                    onDelete={onDeleteFile}
                    onView={onViewFile}
                    uploading={uploadingFile}
                    deletingId={deletingFileId}
                    disabled={disabled || !requestId}
                />
            </Box>
        </Box>
    )
}
