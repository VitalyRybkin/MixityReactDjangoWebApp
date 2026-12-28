import api from '../api.js'

// Keep the PNG in memory for this export only. Data URLs survive html2canvas cloning.
export async function loadDocumentSeal(kind, id) {
    const { data } = await api.get(`/api/common/${kind}/${encodeURIComponent(id)}/seal/`, {
        responseType: 'blob',
    })
    if (data?.type !== 'image/png' || !data.size) throw new Error('Не удалось загрузить печать.')

    const src = await new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result)
        reader.onerror = () => reject(reader.error)
        reader.readAsDataURL(data)
    })
    const image = new Image()
    image.src = src
    await image.decode()
    return src
}
