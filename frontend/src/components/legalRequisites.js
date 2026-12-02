export const legalRequisitesGroups = [
    {
        title: 'Регистрационные данные',
        fields: [
            ['inn', 'ИНН'],
            ['kpp', 'КПП'],
            ['ogrn', 'ОГРН'],
            ['legal_address', 'Юридический адрес'],
        ],
    },
    {
        title: 'Банковские реквизиты',
        fields: [
            ['bank_name', 'Наименование банка'],
            ['bank_bik', 'БИК'],
            ['bank_account', 'Расчётный счёт'],
            ['correspondent_account', 'Корреспондентский счёт'],
        ],
    },
    {
        title: 'Подписант',
        fields: [
            ['signer_name', 'ФИО подписанта'],
            ['signer_position', 'Должность'],
            ['signer_authority', 'Основание полномочий'],
        ],
    },
]

export function legalRequisitesFormValues(record) {
    return Object.fromEntries(
        legalRequisitesGroups.flatMap(({ fields }) => fields.map(([field]) => [field, record?.[field] ?? ''])),
    )
}
