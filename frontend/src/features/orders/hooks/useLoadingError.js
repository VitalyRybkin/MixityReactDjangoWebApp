import { useEffect } from 'react'

export function useLoadingError(
    setError,
    { loadResourceError, loadOrderError, loadObjectPricesError, loadWarehousePricesError },
) {
    useEffect(() => {
        if (loadResourceError) {
            setError(loadResourceError?.response?.data?.detail || 'Ошибка загрузки данных')
        } else if (loadOrderError) {
            setError(loadOrderError?.response?.data?.detail || 'Ошибка загрузки заказа')
        } else if (loadObjectPricesError) {
            setError(
                loadObjectPricesError.response?.status === 403
                    ? 'Нет доступа к ценам объекта'
                    : loadObjectPricesError.response?.data?.detail || 'Ошибка загрузки цен объекта',
            )
        } else if (loadWarehousePricesError) {
            setError(loadWarehousePricesError?.response?.data?.detail || 'Ошибка загрузки цен склада')
        } else {
            setError(null)
        }
    }, [loadResourceError, loadOrderError, loadObjectPricesError, loadWarehousePricesError, setError])
}
