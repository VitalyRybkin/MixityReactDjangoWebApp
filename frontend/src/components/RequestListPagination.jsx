import TablePagination from '@mui/material/TablePagination'

export default function RequestListPagination({ count, page, pageSize, onChange, disabled }) {
    // The API numbers pages from one. The total may be unknown during a page change.
    const currentPage = count == null ? page : Math.min(page, Math.max(1, Math.ceil(count / pageSize)))

    return (
        <TablePagination
            component="div"
            aria-label={`Страница ${currentPage}`}
            count={count ?? -1}
            page={currentPage - 1}
            rowsPerPage={pageSize}
            rowsPerPageOptions={[10, 25, 50]}
            labelRowsPerPage="Строк на странице:"
            labelDisplayedRows={({ from, to, count }) => (count < 0 ? '—' : `${from}–${to} из ${count}`)}
            getItemAriaLabel={(type) => (type === 'next' ? 'Следующая страница' : 'Предыдущая страница')}
            onPageChange={(_, index) => onChange(index + 1, pageSize)}
            onRowsPerPageChange={(event) => onChange(1, Number(event.target.value))}
            disabled={disabled}
            slotProps={{
                actions: { nextButton: { disabled: disabled || count == null || currentPage * pageSize >= count } },
            }}
            sx={{ '& .MuiTablePagination-toolbar': { flexWrap: 'wrap', justifyContent: 'flex-end' } }}
        />
    )
}
