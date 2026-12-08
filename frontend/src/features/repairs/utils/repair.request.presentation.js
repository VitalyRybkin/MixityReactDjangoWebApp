import { parseFixed } from '../../../utils/decimal.js'

export const repairLogisticsLabels = {
    delivery: 'Доставка',
    pickup: 'Вывоз',
    replacement: 'Замена',
}

export const repairLogisticsFilterOptions = {
    null: 'Обычный ремонт',
    ...repairLogisticsLabels,
}

const repairLocationLabels = {
    site: 'Ремонт на объекте',
    workshop: 'Ремонт в мастерской',
}

export const getRepairScenarioLabel = ({ location, logistics_type }) =>
    repairLogisticsLabels[logistics_type] ?? repairLocationLabels[location] ?? location ?? ''

export const isRepairAgreementEligible = (request) => (parseFixed(request?.rebillable_sum, 2) ?? 0n) > 0n
