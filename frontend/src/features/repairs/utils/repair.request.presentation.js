export const repairLogisticsLabels = {
    delivery: 'Доставка',
    pickup: 'Вывоз',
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
