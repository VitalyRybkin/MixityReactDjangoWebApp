import React, { useEffect, useMemo, useState } from 'react'

import ClearIcon from '@mui/icons-material/Clear'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import { Box, Button, CircularProgress, IconButton, InputAdornment, TextField, Typography } from '@mui/material'

import { useQueryClient } from '@tanstack/react-query'

import { useAuth } from '../../pages/auth/context/useAuth.js'
import { PERMISSIONS } from '../../pages/auth/permissions.js'

import { catalogProductSx as sx } from './CatalogPrices.styles.js'
import { productKeys, useHasSalesPrice } from './utils/catalog.queries.js'
import { usePriceObjects } from './utils/priceObjects.js'

function ObjectButton({ productId, customer, object, selected, onSelect }) {
    const { hasPermission } = useAuth()
    const canPreview = [PERMISSIONS.orders.view, PERMISSIONS.orders.add, PERMISSIONS.orders.change].some(hasPermission)
    const queryClient = useQueryClient()
    const history = queryClient.getQueryState(productKeys.salesPrices(productId, object.id, 1))
    const count = history?.status === 'success' && !history.isInvalidated ? history.data.count : undefined
    const preview = useHasSalesPrice(productId, object.id, canPreview && !selected && count == null)
    const empty = count === 0 || (count == null && !selected && canPreview && preview.isSuccess && !preview.data)

    return (
        <Button
            aria-pressed={selected}
            onClick={() => onSelect({ type: 'sale', customer, entity: object })}
            sx={[sx.entityButton, sx.objectButton, selected && sx.entityButtonSelected]}
        >
            {object.name}
            {empty && (
                <Typography component="span" variant="caption" color="text.secondary" sx={{ whiteSpace: 'nowrap' }}>
                    Нет цен
                </Typography>
            )}
        </Button>
    )
}

function CustomerObjects({ productId, customer, selection, onSelect }) {
    const { objects, isLoading, isError } = usePriceObjects(customer.id)

    if (isLoading) return <CircularProgress size={20} sx={{ ml: 4 }} />
    if (isError || !objects.length) {
        return (
            <Typography variant="body2" color="text.secondary" sx={{ pl: 4, py: 1 }}>
                {isError ? 'Не удалось загрузить объекты' : 'У покупателя нет объектов'}
            </Typography>
        )
    }

    return objects.map((object) => (
        <ObjectButton
            key={object.id}
            productId={productId}
            customer={customer}
            object={object}
            selected={selection?.type === 'sale' && selection.entity.id === object.id}
            onSelect={onSelect}
        />
    ))
}

function SalesSidebar({ productId, customers, customersError, selection, onSelect }) {
    const [search, setSearch] = useState('')
    const [expanded, setExpanded] = useState(null)

    // A sale can be created for a different customer in the dialog.
    useEffect(() => {
        if (selection?.type === 'sale') {
            setExpanded(selection.customer.id)
            setSearch((value) =>
                selection.customer.name.toLowerCase().includes(value.trim().toLowerCase()) ? value : '',
            )
        }
    }, [selection])

    const filteredCustomers = useMemo(() => {
        const value = search.trim().toLowerCase()
        return customers.filter((customer) => customer.name.toLowerCase().includes(value))
    }, [customers, search])

    return (
        <Box sx={sx.sidebarSection}>
            <Typography variant="h6" sx={sx.sidebarTitle}>
                Цены продажи
            </Typography>

            <TextField
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Поиск покупателя"
                size="small"
                fullWidth
                sx={sx.search}
                slotProps={{
                    input: {
                        endAdornment: search ? (
                            <InputAdornment position="end">
                                <IconButton size="small" onClick={() => setSearch('')} edge="end">
                                    <ClearIcon fontSize="small" />
                                </IconButton>
                            </InputAdornment>
                        ) : null,
                    },
                }}
            />

            <Box sx={sx.entityList}>
                {filteredCustomers.map((customer) => {
                    const open = expanded === customer.id
                    return (
                        <Box key={customer.id}>
                            <Button
                                aria-expanded={open}
                                onClick={() => setExpanded(open ? null : customer.id)}
                                endIcon={open ? <ExpandLessIcon /> : <ExpandMoreIcon />}
                                sx={[sx.entityButton, sx.customerButton]}
                            >
                                {customer.name}
                            </Button>
                            {open && (
                                <CustomerObjects
                                    productId={productId}
                                    customer={customer}
                                    selection={selection}
                                    onSelect={onSelect}
                                />
                            )}
                        </Box>
                    )
                })}
            </Box>

            {filteredCustomers.length === 0 && (
                <Typography variant="body2" color="text.secondary" sx={sx.noResults}>
                    {customersError ? 'Не удалось загрузить покупателей' : 'Покупатели не найдены'}
                </Typography>
            )}
        </Box>
    )
}

export default function PriceSidebar({ canViewSales, warehouses, selection, onSelect, ...salesProps }) {
    return (
        <Box sx={sx.sidebar}>
            {canViewSales && <SalesSidebar {...salesProps} selection={selection} onSelect={onSelect} />}

            <Box sx={sx.sidebarSection}>
                <Typography variant="h6" sx={sx.sidebarTitle}>
                    Закупочные цены
                </Typography>

                <Box sx={sx.entityList}>
                    {warehouses.map((warehouse) => {
                        const selected = selection?.type === 'purchase' && selection.entity.id === warehouse.id

                        return (
                            <Button
                                key={warehouse.id}
                                onClick={() =>
                                    onSelect({
                                        type: 'purchase',
                                        entity: warehouse,
                                    })
                                }
                                sx={[sx.entityButton, selected && sx.entityButtonSelected]}
                            >
                                {warehouse.name}
                            </Button>
                        )
                    })}
                </Box>
            </Box>
        </Box>
    )
}
