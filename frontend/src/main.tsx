import '@fontsource-variable/inter/index.css'
import './index.css'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { loadRuntimeConfig, USE_MOCK_API } from './config'

const root = createRoot(document.getElementById('root')!)

function renderApp() {
  root.render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

if (USE_MOCK_API) {
  renderApp()
} else {
  // Show something small while we ask the server where the backend is (/config.json).
  root.render(
    <div role="status" className="flex min-h-viewport items-center justify-center bg-background text-sm text-muted-foreground">
      <span className="mr-3 h-4 w-4 animate-spin rounded-full border-2 border-border-strong border-t-transparent" aria-hidden="true" />
      Starting StudyPartner AI…
    </div>,
  )
  void loadRuntimeConfig().then(renderApp)
}
