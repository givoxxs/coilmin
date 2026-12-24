import { downloads } from '../../api/client'
import type { PlanSummary } from '../../api/types'
import { LinkButton } from '../../components/Button'
import { useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import css from './Downloads.module.css'

/** Files for the line, the office and whoever doubts the figures. */
export function Downloads({ plan }: { plan: PlanSummary }) {
  const { t, lang } = useI18n()
  const { units } = useFormat()
  const refused = plan.verified === false
  const papers = units.width === 'in' ? (['letter', 'a4'] as const) : (['a4', 'letter'] as const)
  return (
    <section className={`panel ${css.files}`} aria-labelledby="plan-files">
      <h2 id="plan-files" tabIndex={-1}>{t('plan.files.title')}</h2>
      {refused ? (
        <p className={css.warning}>{t('plan.files.refused')}</p>
      ) : (
        <>
          <div>
            <h3>{t('plan.files.tickets')}</h3>
            <p className="muted small">{t('plan.files.ticketsText')}</p>
            {!plan.feasible && <p className={`small ${css.warning}`}>{t('plan.files.broken')}</p>}
            <div className="row">
              {papers.map((paper) => (
                <LinkButton key={paper} small icon="download" href={downloads.ticketsPdf(plan.id, lang, paper)} download>
                  {`PDF, ${paper === 'a4' ? 'A4' : 'Letter'}`}
                </LinkButton>
              ))}
            </div>
          </div>
          <div>
            <h3>{t('plan.files.table')}</h3>
            <div className="row">
              <LinkButton small icon="download" href={downloads.planXlsx(plan.id, lang)} download>
                Excel
              </LinkButton>
              <LinkButton small icon="download" href={downloads.planCsv(plan.id)} download>
                CSV
              </LinkButton>
            </div>
          </div>
        </>
      )}
      <div>
        <h3>{t('plan.files.certificate')}</h3>
        <p className="muted small">{t(refused || !plan.feasible ? 'plan.files.certificateBad' : 'plan.files.certificateText')}</p>
        <div className="row">
          <LinkButton small href={`${downloads.certificateHtml(plan.id, lang)}&view=1`} target="_blank" rel="noreferrer">
            {t('plan.files.look')}
          </LinkButton>
          <LinkButton small icon="download" href={downloads.certificateHtml(plan.id, lang)} download>
            {t('plan.files.page')}
          </LinkButton>
          <LinkButton small icon="download" href={downloads.certificateJson(plan.id)} download>
            JSON
          </LinkButton>
        </div>
      </div>
    </section>
  )
}
