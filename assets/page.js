// The small calculation on the page. Nothing is sent anywhere.
const form = document.querySelector('.calc form')
const out = document.querySelector('.calc output strong')
const { lang } = document.documentElement
const [decimal, currency, digits] = lang === 'vi' ? [',', 'VND', 0] : ['.', form.dataset.currency, 0]
const show = new Intl.NumberFormat(lang === 'vi' ? 'vi-VN' : 'en-US', { style: 'currency', currency, maximumFractionDigits: digits })
const plain = new Intl.NumberFormat(lang === 'vi' ? 'vi-VN' : 'en-US', { maximumFractionDigits: 3 })

const read = (input) => {
  const text = input.value.replace(/\s/g, '')
  const group = decimal === ',' ? '.' : ','
  return text === '' ? NaN : Number(text.split(group).join('').replace(decimal, '.'))
}

function update() {
  const [tonnes, steel, scrap] = [...form.elements].map(read)
  const year = tonnes * 1000 * 0.01 * (steel - scrap) * 12
  out.textContent = Number.isFinite(year) && year >= 0 ? show.format(year) : '–'
}

form.addEventListener('input', update)
form.addEventListener('focusout', (event) => {
  const value = read(event.target)
  if (Number.isFinite(value)) event.target.value = plain.format(value)
})
form.addEventListener('submit', (event) => event.preventDefault())
update()
