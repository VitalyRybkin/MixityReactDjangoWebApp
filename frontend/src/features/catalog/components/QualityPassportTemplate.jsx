import { formatBatchNumber } from '../../../utils/qualityPassportNumbers.js'

import './QualityPassport.css'

const HEADER_SPEC_NAMES = new Set(['Условное обозначение', 'ТУ'])

function formatDate(dateString) {
    if (!dateString) return '—'
    const parts = String(dateString).split('-')
    if (parts.length !== 3) return String(dateString)
    return `${parts[2]}.${parts[1]}.${parts[0]}`
}

function formatNumber(value) {
    if (value === null || value === undefined || value === '') return '—'
    const numeric = Number(value)
    if (!Number.isFinite(numeric)) return String(value)
    return new Intl.NumberFormat('ru-RU', {
        maximumFractionDigits: 3,
    }).format(numeric)
}

function findSpec(specifications, name) {
    return specifications.find((spec) => spec.name?.trim() === name)?.value ?? ''
}

function actualValue(value) {
    return String(value ?? '').trim() ? value : null
}

function fullWidthText(spec) {
    const unit = spec.unit_display?.trim()
    // Some legacy rows already include the unit in the name or the norm.
    function withoutUnit(text) {
        const part = String(text ?? '').trim()
        if (!unit || !part.endsWith(unit)) return part
        const base = part.slice(0, -unit.length)
        return /[\s,\d]$/.test(base) ? base.replace(/,?\s*$/, '') : part
    }

    const name = withoutUnit(spec.name)
    const value = withoutUnit(spec.value)
    let text = name
    if (value && name !== value && !name.endsWith(` ${value}`)) {
        if (!name || value.startsWith(`${name} `)) {
            text = value
        } else if (/[—–:,-]$/.test(name)) {
            text = name + ' ' + value.replace(/^[—–:,-]\s+/, '')
        } else {
            const separator = /^[—–:,а-яё]/.test(value) ? ' ' : ' — '
            text = name + separator + value
        }
    }
    if (unit) text += ' ' + unit

    const actual = actualValue(spec.passport_value)
    return text + (spec.passport_footnote ? '*' : '') + (actual == null ? '' : ` (фактически: ${actual})`)
}

function splitDesignation(value) {
    const text = String(value ?? '').trim()
    const index = text.toLocaleUpperCase('ru-RU').indexOf('ГОСТ')
    const description = index === -1 ? text : text.slice(0, index).trim()
    const standard = index === -1 ? '' : text.slice(index).trim()

    const letters = description.replace(/[^a-zа-яё]/gi, '')
    const isUpperCase = letters.length > 0 && letters === letters.toLocaleUpperCase('ru-RU')
    const formattedDescription = isUpperCase
        ? `${description[0]}${description.slice(1).toLocaleLowerCase('ru-RU')}`
        : description

    return { description: formattedDescription, standard }
}

function SpecificationTable({ rows, offset = 0 }) {
    return (
        <table className="qp-specs">
            <colgroup>
                <col className="qp-number" />
                <col className="qp-parameter" />
                <col className="qp-result" />
                <col className="qp-result" />
            </colgroup>
            <thead>
                <tr>
                    <th>
                        № <span className="qp-header-break">п/п</span>
                    </th>
                    <th>Параметры</th>
                    <th>Норма</th>
                    <th>Фактические значения</th>
                </tr>
            </thead>
            <tbody>
                {rows.map((spec, index) => (
                    <tr key={spec.id ?? `${spec.name}-${index}`}>
                        <td>{offset + index + 1}</td>
                        {spec.passport_full_width === true ? (
                            <td colSpan={3}>{fullWidthText(spec)}</td>
                        ) : (
                            <>
                                <td>
                                    {spec.name}
                                    {spec.unit_display && (
                                        <>
                                            {', '}
                                            <span className="qp-unit">{spec.unit_display}</span>
                                        </>
                                    )}
                                    {spec.passport_footnote ? '*' : ''}
                                </td>
                                <td>{spec.value}</td>
                                <td>{actualValue(spec.passport_value) ?? '—'}</td>
                            </>
                        )}
                    </tr>
                ))}
            </tbody>
        </table>
    )
}

export default function QualityPassportTemplate({ passport, sealSrc, splitAt }) {
    const specifications = passport.specifications ?? []
    const designation = splitDesignation(findSpec(specifications, 'Условное обозначение'))
    const technicalConditions = findSpec(specifications, 'ТУ')
    const technicalSpecs = specifications.filter(
        (spec) => spec.to_passport !== false && !HEADER_SPEC_NAMES.has(spec.name?.trim()),
    )

    const footnote = technicalSpecs.some((spec) => spec.passport_footnote) && passport.specification_footnote

    const productUnit = passport.product?.product_unit
    const packageWeight = passport.product?.is_piece_based ? productUnit?.value : null

    return (
        <article className="qp-page">
            <header className="qp-company">
                <div className="qp-company-name">ООО «A.С.П. Основа»</div>
                <div>195213, г. Санкт-Петербург, пр. Шаумяна, д.46, пом. 61</div>
                <div>Электронная почта: info@biznesstroy.net</div>
                <div>Веб-адрес: www.mixity.ru</div>
            </header>

            <section className="qp-heading">
                <h1>ПАСПОРТ КАЧЕСТВА № {passport.number}</h1>
                <p className="qp-issued">От {formatDate(passport.issue_date)} г.</p>
                <h2>{passport.product?.title || passport.product?.name || ''}</h2>
                {designation.description && <p className="qp-designation">{designation.description}</p>}
                {designation.standard && <p className="qp-standard">{designation.standard}</p>}
                {technicalConditions && (
                    <p className="qp-technical-conditions">ТУ {String(technicalConditions).replace(/^ТУ\s*/i, '')}</p>
                )}
            </section>

            <dl className="qp-details">
                <dt>Номер партии –</dt>
                <dd>{formatBatchNumber(passport.batch_number) || '—'}</dd>
                <dt>Дата изготовления –</dt>
                <dd>{formatDate(passport.production_date)}</dd>
                <dt>Количество –</dt>
                <dd>{formatNumber(passport.quantity)} т</dd>
                {packageWeight != null && (
                    <>
                        <dt>Масса упаковки –</dt>
                        <dd>{formatNumber(packageWeight)} кг</dd>
                    </>
                )}
            </dl>

            <h3 className="qp-section-heading">Технические показатели</h3>
            <SpecificationTable rows={technicalSpecs.slice(0, splitAt)} />
            {splitAt != null && (
                <>
                    <h3 className="qp-section-heading qp-continuation">
                        Паспорт качества № {passport.number} (продолжение)
                    </h3>
                    <SpecificationTable rows={technicalSpecs.slice(splitAt)} offset={splitAt} />
                </>
            )}
            {footnote && <p className="qp-footnote">* {footnote}</p>}

            <footer className="qp-signature">
                <span>Главный технолог</span>
                <img className="qp-seal" src={sealSrc} alt="" />
                <span>Мишенькин Е. А.</span>
            </footer>
        </article>
    )
}
