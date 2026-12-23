import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ToastProvider } from '../components/Toast'
import { I18nProvider } from '../i18n'
import '../styles/base.css'
import { Gallery } from './Gallery'

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <I18nProvider>
      <ToastProvider>
        <Gallery />
      </ToastProvider>
    </I18nProvider>
  </StrictMode>,
)
