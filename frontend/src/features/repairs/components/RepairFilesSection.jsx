import { useRef, useState } from 'react'

import { Box, Link, Stack, TextField, Typography } from '@mui/material'

import DeleteAction from '../../../components/ui/buttons/DeleteAction.jsx'
import UploadAction from '../../../components/ui/buttons/UploadAction.jsx'
import ViewAction from '../../../components/ui/buttons/ViewAction.jsx'

export default function RepairFilesSection({
    title,
    files = [],
    onUpload,
    onDelete,
    onView,
    uploading = false,
    deletingId = null,
    disabled = false,
}) {
    const inputRef = useRef(null)
    const [fileName, setFileName] = useState('')

    const handleSelectFile = async (event) => {
        const input = event.currentTarget
        const file = input.files?.[0]
        input.value = ''

        if (!file || disabled || uploading || !fileName.trim()) {
            return
        }

        const uploaded = await onUpload({
            file,
            fileName,
        })

        if (uploaded) setFileName('')
    }

    return (
        <Box>
            <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                {title}
            </Typography>

            <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
                <TextField
                    size="small"
                    placeholder="Название файла"
                    value={fileName}
                    onChange={(event) => setFileName(event.target.value)}
                    disabled={disabled || uploading}
                    fullWidth
                />

                <UploadAction
                    loading={uploading}
                    disabled={disabled || !fileName.trim()}
                    onClick={() => inputRef.current?.click()}
                    title={uploading ? 'Загрузка файла...' : 'Загрузить файл'}
                />

                <input
                    ref={inputRef}
                    type="file"
                    hidden
                    accept=".pdf,.jpg,.jpeg"
                    disabled={disabled || uploading}
                    onChange={handleSelectFile}
                />
            </Stack>

            {files.length === 0 ? (
                <Typography variant="body2" color="text.secondary">
                    Файлы не загружены
                </Typography>
            ) : (
                <Stack spacing={0.5}>
                    {files.map((file) => {
                        const viewProps = onView ? {
                            component: 'button',
                            type: 'button',
                            onClick: () => onView(file),
                            disabled: disabled || !file.file,
                        } : { component: 'a', href: file.file, target: '_blank', rel: 'noopener noreferrer' }

                        return (
                            <Stack
                                key={file.id}
                                direction="row"
                                alignItems="center"
                                justifyContent="space-between"
                                spacing={1}
                            >
                                <Link
                                    {...viewProps}
                                    underline="hover"
                                    sx={{
                                        minWidth: 0,
                                        overflow: 'hidden',
                                        textOverflow: 'ellipsis',
                                        whiteSpace: 'nowrap',
                                    }}
                                >
                                    <Stack spacing={0.5}>{file.file_name || `Файл ${file.id}`}</Stack>
                                </Link>

                                <Stack direction="row" alignItems="center" spacing={0.5}>
                                    <ViewAction
                                        {...viewProps}
                                        {...(onView && { title: 'Открыть файл', 'aria-label': 'Открыть файл' })}
                                    />
                                    <DeleteAction
                                        onClick={() => onDelete(file.id)}
                                        disabled={disabled}
                                        loading={deletingId === file.id}
                                    />
                                </Stack>
                            </Stack>
                        )
                    })}
                </Stack>
            )}
        </Box>
    )
}
