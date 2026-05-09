import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/dseg7-classic'
import './styles/tokens.css'
import './styles/typography.css'
import './styles/reset.css'
import './styles/animations.css'
import './styles/layout.css'
import './styles/components.css'
import './index.css'
import App from './App.jsx'
import { NotificationProvider } from './context/NotificationContext.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <NotificationProvider>
      <App />
    </NotificationProvider>
  </StrictMode>,
)
